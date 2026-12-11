import json
from urllib.parse import urlparse

from gate.analyzers.calls import WRITE_METHODS, facts_for_call
from gate.models import Facts, Ref, Submission
from gate.policy import Policy

HTTP_NODE = "n8n-nodes-base.httpRequest"
APPROVAL_NODE = "n8n-nodes-base.wait"
# steps that only route or reshape data. Anything else may send it somewhere this scanner cannot read.
# shortcut: the inside of a Code node is not read; scan its jsCode when workflows start using it to call out.
QUIET_NODES = {"n8n-nodes-base." + n for n in ("scheduleTrigger", "manualTrigger", "webhook", "wait", "if", "switch", "set", "merge", "filter", "noOp", "code", "respondToWebhook", "splitInBatches", "aggregate", "sort", "limit", "dateTime")}


class WorkflowWalker:
    """Walks an n8n flow from its triggers along every branch, tracking whether an approval step came first."""

    layer = "workflow-walker"

    def __init__(self, policy: Policy) -> None:
        self._policy = policy

    def applies_to(self, sub: Submission) -> bool:
        return sub.manifest.type == "workflow"

    def analyze(self, sub: Submission) -> Facts:
        flow = json.loads(sub.artifact)
        nodes = {n["name"]: n for n in flow["nodes"]}
        reached = self._reach(nodes, flow.get("connections", {}))

        parts: list[Facts] = []
        for name, approved_flags in reached.items():
            node = nodes[name]
            if node["type"] != HTTP_NODE:
                if node["type"] not in QUIET_NODES:
                    parts.append(Facts(unreviewed_steps=[Ref(value=node["type"], location=f"node:{name}", layer=self.layer)]))
                continue
            params = node.get("parameters", {})
            host = urlparse(params.get("url", "")).hostname or ""
            method = params.get("method", "GET").upper()
            found = facts_for_call(self._policy, host, method, f"node:{name}", self.layer)
            if method in WRITE_METHODS and False in approved_flags:
                found.unapproved_writes.extend(found.writes)
            parts.append(found)
        return Facts.merge(parts)

    @staticmethod
    def _reach(nodes: dict[str, dict], connections: dict) -> dict[str, set[bool]]:
        """For each reachable node: was an approval step upstream on each path that gets there?"""
        reached: dict[str, set[bool]] = {}
        targets = {edge["node"] for c in connections.values() for branch in c.get("main", []) for edge in branch}
        stack = [(n, False) for n, node in nodes.items() if n not in targets or node["type"].lower().endswith("trigger")]  # a webhook is a start too
        while stack:
            name, approved = stack.pop()
            if name not in nodes or approved in reached.get(name, set()):
                continue
            reached.setdefault(name, set()).add(approved)
            approved_after = approved or nodes[name]["type"] == APPROVAL_NODE
            for branch in connections.get(name, {}).get("main", []):
                stack.extend((edge["node"], approved_after) for edge in branch)
        return {**{n: {False} for n in nodes}, **reached}  # a loop with no way in is still checked
