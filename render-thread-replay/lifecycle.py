"""Bounded toolbox-host lifecycle calibration; runs no workload."""
import json
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener

from replay import now


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Toolbox:
    def __init__(self, token):
        self.opener = build_opener(NoRedirect())
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self.request_id = 0
        result = self.rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "render-lifecycle", "version": "1"},
        })
        self.headers["MCP-Protocol-Version"] = result["protocolVersion"]
        self.rpc("notifications/initialized", notification=True)

    def rpc(self, method, params=None, *, notification=False):
        self.request_id += 1
        body = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notification:
            body["id"] = self.request_id
        req = Request("https://toolbox-spike.onrender.com/mcp",
                      json.dumps(body).encode(), self.headers)
        with self.opener.open(req, timeout=60) as response:
            session = response.headers.get("Mcp-Session-Id")
            if session:
                self.headers["Mcp-Session-Id"] = session
            if notification:
                return None
            if response.headers.get_content_type() == "text/event-stream":
                for line in response:
                    if line.startswith(b"data:"):
                        reply = json.loads(line[5:])
                        if reply.get("id") == self.request_id:
                            break
                else:
                    raise RuntimeError("MCP stream closed without a reply")
            else:
                reply = json.load(response)
        if reply.get("id") != self.request_id or "result" not in reply:
            raise RuntimeError(f"MCP failed: {method}")
        return reply["result"]

    def call(self, name):
        result = self.rpc("tools/call", {"name": name, "arguments": {}})
        if result.get("isError"):
            raise RuntimeError(f"Toolbox call failed: {name}")
        if name == "host_status":
            return result.get("structuredContent") or json.loads(result["content"][0]["text"])
        return result


def calibrate(call, record, *, clock=time.monotonic, sleep=time.sleep, pause_seconds=0):
    def wait_for(predicate, timeout):
        deadline = clock() + timeout
        while clock() < deadline:
            if predicate(call("host_status")):
                return
            sleep(3)
        raise TimeoutError("Host state did not converge")

    initial = call("host_status")["status"]
    record["initial_status"] = initial
    if initial != "TERMINATED":
        raise RuntimeError("Refusing to take ownership of an active host")

    try:
        call("host_start")
        wait_for(lambda s: s["status"] == "RUNNING" and s.get("ready") is True, 300)
        record["ready_at"] = now()
        if pause_seconds:
            # Steering window: hold the host up so a human can jump into Delta
            # and steer the (possibly stubborn) agent before we tear down.
            record["pause_seconds"] = pause_seconds
            sleep(pause_seconds)
            record["resumed_at"] = now()
    finally:
        status = call("host_status")["status"]
        if status not in ("TERMINATED", "STOPPING"):
            call("host_stop")
        wait_for(lambda s: s["status"] == "TERMINATED", 180)
        record["terminated_at"] = now()
