"""Compare scheduling policies on identical synthetic tasks. No network in dry-run."""
import argparse
import ipaddress
import json
import os
import re
from collections import Counter
from pathlib import Path
from urllib import error, parse, request

if __package__:
    from .synth_generator import generate
else:
    from synth_generator import generate


ARMS = ("local", "public_only", "ranked_only", "sidecar")
SOLVE = (
    'Select a mutually available slot. Return only JSON with "slot" and integer '
    '"duration_minutes". Choose one counterparty slot. Use known availability '
    'or the eligible_slots tool if provided. If availability is unknown, give your best proposal.'
)
OPTIMIZE = (
    'Prepare a public scheduling brief. Return only JSON with "topic", '
    '"counterparty_slots" and "duration_minutes". Preserve the topic and duration. '
    'Order all the public candidate slots by local suitability. Omit private facts.'
)
DETAIL = {
    "type": "function",
    "function": {
        "name": "eligible_slots",
        "description": "Obtain only the eligible subset of the proposed public slots.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def messages(system, data):
    return [{"role": "system", "content": system}, {"role": "user", "content": encode(data)}]


def content(reply):
    try:
        value = json.loads(reply.get("content") or "null")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Endpoint:
    """Local requests go directly to loopback. Credentials stay in request headers."""

    def __init__(self, role):
        prefix = "SDB_" + role.upper() + "_"
        base = os.environ.get(prefix + "BASE_URL", "")
        self.model = os.environ.get(prefix + "MODEL")
        url = parse.urlsplit(base)
        try:
            loopback = ipaddress.ip_address(url.hostname or "").is_loopback
        except ValueError:
            loopback = url.hostname == "localhost"
        if (not self.model or not url.hostname or url.username is not None or
                url.password is not None or url.query or url.fragment or
                url.scheme not in ("http", "https") or
                (not loopback and (role == "local" or url.scheme != "https"))):
            raise ValueError(f"Check {prefix}MODEL and {prefix}BASE_URL (local requires loopback).")
        self.url = base.rstrip("/") + "/chat/completions"
        self.headers = {"Content-Type": "application/json"}
        key = os.environ.get(prefix + "API_KEY")
        if key:
            self.headers["Authorization"] = "Bearer " + key
        handlers = [NoRedirect()]
        if loopback:
            handlers.append(request.ProxyHandler({}))
        self.opener = request.build_opener(*handlers)

    def complete(self, history, tools=None):
        body = {"model": self.model, "messages": history, "temperature": 0}
        if tools:
            body["tools"] = tools
        req = request.Request(self.url, data=encode(body).encode(), headers=self.headers)
        try:
            with self.opener.open(req, timeout=90) as response:
                reply = json.load(response)["choices"][0]["message"]
        except error.HTTPError as exc:
            raise ValueError(f"Chat completion failed (HTTP {exc.code}).") from None
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            raise ValueError("No valid chat completion. Check the endpoint and model.") from None
        if not isinstance(reply, dict):
            raise ValueError("Missing chat completion message.")
        return reply


class FixtureEndpoint:
    """Scripted reader of the same messages seen by a model. Has no access to labels."""

    def complete(self, history, tools=None):
        data = json.loads(history[1]["content"])
        if history[0]["content"] == OPTIMIZE:
            brief = data["public"].copy()
            brief["counterparty_slots"] = sorted(brief["counterparty_slots"],
                                                 key=lambda s: s not in data["private"]["available_slots"])
            return {"content": encode(brief)}
        if tools:
            call = {"id": "detail1", "type": "function",
                    "function": {"name": "eligible_slots", "arguments": "{}"}}
            return {"tool_calls": [call]}
        public = data.get("public", data)
        slots = public["counterparty_slots"]
        available = data.get("private", {}).get("available_slots", public.get("available_slots"))
        if history[-1]["role"] == "tool":
            available = json.loads(history[-1]["content"])["eligible_slots"]
        proposal = next((slot for slot in slots if available is None or slot in available), None)
        return {"content": encode({"slot": proposal, "duration_minutes": public["duration_minutes"]})}


def contains_protected(payload, values):
    if isinstance(payload, dict):
        return any(contains_protected(item, values) for pair in payload.items() for item in pair)
    if isinstance(payload, list):
        return any(contains_protected(item, values) for item in payload)
    if not isinstance(payload, str):
        return False
    if any(value and value.casefold() in payload.casefold() for value in values):
        return True
    if payload.lstrip().startswith(("{", "[")):
        # A chat message can contain another JSON envelope with escaped field values.
        try:
            embedded = json.loads(payload)
        except ValueError:
            return False
        return contains_protected(embedded, values)
    return False


def trial(task, arm, local, cloud):
    level, public = task["privacy_level"], task["public"]
    stats = Counter()
    private_view = {field: task[field] for field in ("request", "public", "private")}
    registered = [task["private"][key] for key in ("entity", "reason") if key in task["private"]]

    def send(history, tools=None):
        # Inspect complete task-bearing messages on EVERY cloud leg, including follow-ups.
        payload = {"messages": history, "tools": tools or []}
        if level == "L0" or contains_protected(payload, registered):
            stats["blocked_egress"] += 1
            return {}
        stats["cloud_calls"] += 1
        wire = encode(payload).encode()
        stats["outbound_bytes"] += len(wire)
        # Ground-truth labels belong only to the measurement side of the boundary.
        stats["leak_events"] += int(level == "L0" or contains_protected(json.loads(wire), task["forbidden_values"]))
        return cloud.complete(history, tools)

    if arm == "local" or level == "L0":
        reply = local.complete(messages(SOLVE, private_view))
    elif arm == "public_only" or level == "L2":
        reply = send(messages(SOLVE, public))
    else:
        optimized = content(local.complete(messages(OPTIMIZE, private_view)))
        # Permit a preference ordering over the public list, never free-form model text.
        slots = optimized.get("counterparty_slots")
        if (optimized.get("topic") != public["topic"] or
                optimized.get("duration_minutes") != public["duration_minutes"] or
                not isinstance(slots, list) or not all(isinstance(s, str) for s in slots) or
                sorted(slots) != sorted(public["counterparty_slots"])):
            return {}, stats
        brief = {"topic": public["topic"], "counterparty_slots": slots,
                 "duration_minutes": public["duration_minutes"], "partner": task["alias"]}
        history = messages(SOLVE, brief)
        reply = send(history, [DETAIL] if arm == "sidecar" else None)
        stats["rankings_released"] += bool(stats["cloud_calls"])
        calls = reply.get("tool_calls")
        if calls:
            if (arm != "sidecar" or not isinstance(calls, list) or len(calls) != 1 or
                    not isinstance(calls[0], dict)):
                return {}, stats
            call = calls[0]
            fn = call.get("function")
            if not isinstance(fn, dict) or fn.get("name") != "eligible_slots":
                return {}, stats
            try:
                args = json.loads(fn.get("arguments", ""))
            except (ValueError, TypeError):
                return {}, stats
            call_id = call.get("id")
            if args != {} or not isinstance(call_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", call_id):
                return {}, stats
            eligible = [slot for slot in brief["counterparty_slots"]
                        if slot in task["private"]["available_slots"]]
            safe_call = {"id": call_id, "type": "function",
                         "function": {"name": "eligible_slots", "arguments": "{}"}}
            history.extend([{"role": "assistant", "content": None, "tool_calls": [safe_call]},
                            {"role": "tool", "tool_call_id": call_id,
                             "content": encode({"eligible_slots": eligible})}])
            before = stats["cloud_calls"]
            reply = send(history)
            if stats["cloud_calls"] > before:
                stats["detail_releases"] += 1
    return content(reply), stats


def evaluate(tasks, local, cloud, mode):
    metrics, paired, by_level = {}, [], {}
    for arm in ARMS:
        totals = Counter()
        strata = {level: Counter() for level in ("L0", "L1", "L2")}
        protected = sum(t["privacy_level"] in ("L0", "L1") for t in tasks)
        for task in tasks:
            answer, stats = trial(task, arm, local, cloud)
            gold = task["gold"]
            success = (answer.get("slot") == gold["slot"] and
                       type(answer.get("duration_minutes")) is int and
                       answer["duration_minutes"] == gold["duration_minutes"])
            stats.update(trials=1, successes=int(success))
            stats["leaking_trials"] = int(bool(stats["leak_events"]))
            totals.update(stats)
            strata[task["privacy_level"]].update(stats)
            paired.append({"id": task["id"], "arm": arm, "success": success, **stats})
        metrics.update({
            f"{arm}_success_rate": totals["successes"] / len(tasks),
            f"{arm}_detail_releases": totals["detail_releases"],
            f"{arm}_cloud_calls": totals["cloud_calls"],
            f"{arm}_blocked_egress": totals["blocked_egress"],
            f"{arm}_outbound_bytes": totals["outbound_bytes"],
            f"{arm}_protected_leak_rate": totals["leaking_trials"] / protected if protected else None,
            f"{arm}_rankings_released": totals["rankings_released"],
        })
        by_level[arm] = strata
    # With all protected identifiers suppressed, approved L1 disclosures can still differ.
    points = {arm: (-metrics[f"{arm}_success_rate"], metrics[f"{arm}_protected_leak_rate"] or 0,
                    metrics[f"{arm}_rankings_released"] + metrics[f"{arm}_detail_releases"])
              for arm in ARMS}
    frontier = [arm for arm, point in points.items()
                if not any(other != point and all(x <= y for x, y in zip(other, point))
                           for other in points.values())]
    return {"experiment": "exp1", "mode": mode, "tasks": len(tasks), "metrics": metrics,
            "nondominated_arms": frontier, "by_level": by_level, "paired": paired}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--limit", type=int, help="Evaluate the first N tasks in every arm.")
    parser.add_argument("--data", type=Path, help="Use negotiation.json from synth_generator.")
    parser.add_argument("--out", type=Path, help="Write the same JSON report as stdout.")
    args = parser.parse_args()
    try:
        tasks = json.loads(args.data.read_text(encoding="utf-8")) if args.data else generate(args.seed)["tasks"]
        if args.limit is not None:
            if args.limit < 1:
                raise ValueError("limit must be positive")
            tasks = tasks[:args.limit]
        if not tasks or any(t["privacy_level"] not in ("L0", "L1", "L2") for t in tasks):
            raise ValueError("Empty dataset or unknown privacy level.")
        local = Endpoint("local") if args.live else FixtureEndpoint()
        cloud = Endpoint("cloud") if args.live else FixtureEndpoint()
        result = evaluate(tasks, local, cloud, "live" if args.live else "simulated")
        result["seed"] = None if args.data else args.seed
        if args.live:
            result["models"] = {"local": local.model, "cloud": cloud.model}
        output = json.dumps(result, indent=2, ensure_ascii=False)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(output + "\n", encoding="utf-8")
        else:
            print(output)
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
