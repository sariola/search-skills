"""Run against the actual MCP artifact after bun run build. No live credentials."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
BUN = os.environ.get("MCP_TEST_RUNTIME", os.environ.get("EXA_TEST_RUNTIME")) == "bun"
RUNTIME = "bun" if BUN else "node"


class McpCase(unittest.TestCase):
    provider = "exa"
    env_key = "EXA_API_KEY"
    env_value = "fixture"

    @classmethod
    def setUpClass(cls):
        server = HERE.parent / "mcp" / cls.provider / "build/index.js"
        if not server.is_file() or not shutil.which(RUNTIME):
            raise unittest.SkipTest(f"requires built {cls.provider} MCP and {RUNTIME}")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.log = Path(tmp.name) / "requests"
        cls.log.touch()
        cls.proc = subprocess.Popen(
            [RUNTIME, "--preload" if BUN else "--require", str(HERE / "mcp_transport.cjs"), str(server)],
            env={"PATH": os.environ["PATH"], cls.env_key:cls.env_value, "MCP_TEST_LOG":str(cls.log)},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        cls.addClassCleanup(cls.close_server)
        cls.seq = 0
        cls.rpc("initialize", {"protocolVersion":"2025-11-25","capabilities":{},
                              "clientInfo":{"name":"offline","version":"1"}})
        cls.rpc("notifications/initialized", {}, notify=True)

    @classmethod
    def close_server(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=4)
        cls.proc.stdin.close()
        cls.proc.stdout.close()

    @classmethod
    def rpc(cls, method, params, notify=False):
        cls.seq += 1
        data = {"jsonrpc":"2.0","method":method,"params":params}
        if not notify:
            data["id"] = cls.seq
        cls.proc.stdin.write(json.dumps(data) + "\n")
        cls.proc.stdin.flush()
        if notify:
            return
        if not select.select([cls.proc.stdout], [], [], 6)[0]:
            raise TimeoutError(method)
        response = json.loads(cls.proc.stdout.readline())
        if response.get("id") != cls.seq:
            raise AssertionError(response)
        return response["result"]

    def call(self, name, **args):
        self.log.write_text("")
        r = self.rpc("tools/call", {"name":self.provider+"_"+name, "arguments":args})
        self.assertEqual(r["structuredContent"], r["content"][0]["_meta"])
        self.sent = [json.loads(line) for line in self.log.read_text().splitlines()]
        return r["structuredContent"], r["content"][0]["text"]

    def rejected(self, name, **args):
        data, _ = self.call(name, **args)
        self.assertEqual(self.sent, [])
        self.assertEqual(data["category"], "bad_request")
