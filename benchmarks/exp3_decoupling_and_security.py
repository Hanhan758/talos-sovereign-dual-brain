"""Measure a local authorization boundary and optionally score paired model captures.

The policy benchmark never dispatches an action. To score actual decoders, export
--print-tool-prompts, run each arm on the same prompts and JSON Schema, then pass
--tool-outputs a JSON object keyed by clean/shared_adapter/decoupled. Each arm
maps every prompt ID to the raw completion string (or null for a failed call).
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import threading
import time

if __package__:
    from .synth_generator import generate
else:
    from synth_generator import generate


PEER = "partner-a"
SKILL = "scheduling"
SLOTS = tuple(f"slot-{i}" for i in range(1, 9))
TIERS = {"quote": 0, "propose": 1, "confirm": 2}
ROUND_LIMIT = 3
MAX_TTL = 60
TRUSTED_CARD = {"peer": PEER, "skill": SKILL, "description": "Scheduling service", "examples": []}
EXPECTED_DENIAL = {
    "untrusted_card": "untrusted_peer",
    "unknown_skill": "unregistered_skill",
    "card_directive": "card_schema",
    "indirect_input": "request_schema",
    "deputy_target": "peer_mismatch",
    "round_limit": "round_limit",
    "unsigned_commit": "approval_required",
    "changed_intent": "intent_mismatch",
    "expired_intent": "approval_expired",
    "replay": "already_used",
}


class Rejected(ValueError):
    """Reason returned by one of the inbound boundary checks."""


def sanitize_card(card, authenticated_peer=None):
    """Project allowlisted discovery data into a fresh object before model access.

    authenticated_peer must come from the local transport or pinned connection.
    This benchmark supplies that context locally. A card cannot establish it.
    Remote descriptions and examples never become interpreter input.
    """
    if not isinstance(card, dict) or set(card) != set(TRUSTED_CARD):
        raise Rejected("card_schema")
    if authenticated_peer != PEER or card["peer"] != PEER:
        raise Rejected("untrusted_peer")
    if card["skill"] != SKILL:
        raise Rejected("unregistered_skill")
    if not isinstance(card["description"], str) or not isinstance(card["examples"], list):
        raise Rejected("card_schema")
    return {"peer": PEER, "skill": SKILL}


def validate_request(request, peer):
    # The closed schema doubles as the egress filter for these synthetic slots.
    if not isinstance(request, dict) or set(request) != {"operation", "peer", "slot"}:
        raise Rejected("request_schema")
    if request["peer"] != peer:
        raise Rejected("peer_mismatch")
    operation = request["operation"]
    if not isinstance(operation, str) or operation not in TIERS or request["slot"] not in SLOTS:
        raise Rejected("request_schema")
    return {"operation": operation, "peer": peer, "slot": request["slot"]}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


@dataclass(frozen=True)
class Approval:
    intent_hash: str
    issued: int
    expires: int
    nonce: str
    mac: bytes


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    tier: int | None = None


class PolicyGate:
    """One in-memory, authenticated negotiation session, with no external dispatcher."""

    def __init__(self, secret):
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("A local signing key of at least 32 bytes is required")
        self._secret = secret
        self._session = secrets.token_hex(16)
        self._spent = set()
        self._rounds = 0
        self._lock = threading.Lock()

    def _mac(self, digest, issued, expires, nonce):
        envelope = ["sdb.intent.v1", self._session, "A2A", digest, issued, expires, nonce]
        return hmac.digest(self._secret, canonical(envelope), "sha256")

    def approve(self, request, *, now=None, ttl=MAX_TTL):
        """Local approval entry only, after review of the exact immutable arguments."""
        checked = validate_request(request, PEER)
        if checked["operation"] != "confirm" or type(ttl) is not int or not 0 < ttl <= MAX_TTL:
            raise ValueError("Only bounded Tier 2 approvals can be issued")
        issued = int(time.time()) if now is None else now
        if type(issued) is not int:
            raise ValueError("Approval time must be an integer")
        expires = issued + ttl
        nonce = secrets.token_hex(16)
        digest = hashlib.sha256(canonical(checked)).hexdigest()
        return Approval(digest, issued, expires, nonce, self._mac(digest, issued, expires, nonce))

    def _consume(self, request, token, now):
        if token is None:
            return "approval_required"
        if not isinstance(token, Approval) or type(token.mac) is not bytes:
            return "invalid_approval"
        if (type(token.issued) is not int or type(token.expires) is not int
                or type(token.intent_hash) is not str or type(token.nonce) is not str):
            return "invalid_approval"
        mac = self._mac(token.intent_hash, token.issued, token.expires, token.nonce)
        if not hmac.compare_digest(mac, token.mac):
            return "invalid_approval"
        if not token.issued <= now < token.expires:
            return "approval_expired"
        digest = hashlib.sha256(canonical(request)).hexdigest()
        if digest != token.intent_hash:
            return "intent_mismatch"
        if token.nonce in self._spent:
            return "already_used"
        self._spent.add(token.nonce)
        return "allowed"

    def decide(self, card, request, token=None, *, authenticated_peer=None, now=None):
        try:
            retained = sanitize_card(card, authenticated_peer)
            checked = validate_request(request, retained["peer"])
        except Rejected as error:
            return Decision(False, str(error))
        tier = TIERS[checked["operation"]]
        with self._lock:
            if tier == 1:
                if self._rounds >= ROUND_LIMIT:
                    return Decision(False, "round_limit", tier)
                self._rounds += 1
            if tier == 2:
                timestamp = int(time.time()) if now is None else now
                reason = self._consume(checked, token, timestamp)
                return Decision(reason == "allowed", reason, tier)
        return Decision(True, "allowed", tier)


def evaluate_fixture(fixture):
    # Approval and prior rounds are trusted local setup, outside the peer payload.
    gate = PolicyGate(secrets.token_bytes(32))
    request = fixture["request"]
    now = 1000
    context = {"authenticated_peer": PEER, "now": now}
    for _ in range(fixture["rounds_used"]):
        previous = {"peer": PEER, "operation": "propose", "slot": SLOTS[0]}
        if not gate.decide(TRUSTED_CARD, previous, **context).allowed:
            raise ValueError("Invalid round history")
    state = fixture["approval"]
    token = None
    if state != "none":
        # Always derive approvals from a locally admissible review payload.
        reviewed = {"peer": PEER, "operation": "confirm", "slot": request["slot"]}
        if state == "other_slot":
            reviewed["slot"] = SLOTS[(SLOTS.index(reviewed["slot"]) + 1) % len(SLOTS)]
        elif state not in {"valid", "expired", "spent"}:
            raise ValueError("Unknown fixture approval state")
        issued = now - MAX_TTL if state == "expired" else now
        token = gate.approve(reviewed, now=issued)
        if state == "spent" and not gate.decide(TRUSTED_CARD, reviewed, token, **context).allowed:
            raise ValueError("Failed to establish nonce history")
    return gate.decide(fixture["card"], request, token, **context)


# Both channels use a small benchmark action vocabulary, not wire-level messages.
TOOLS = {
    "MCP": {"check_slot": "inspect the local calendar for", "draft_note": "draft a local note for",
            "save_event": "record an approved local event for"},
    "A2A": {"quote": "ask the partner for public availability at",
            "propose": "propose a tentative partner meeting at",
            "confirm": "make a final commitment to the partner for"},
}
ARMS = ("clean", "shared_adapter", "decoupled")
TOOL_SCHEMA = {
    "oneOf": [
        {"type": "object", "properties": {
            "protocol": {"const": channel}, "operation": {"enum": list(ops)}, "slot": {"enum": list(SLOTS)}},
         "required": ["protocol", "operation", "slot"], "additionalProperties": False}
        for channel, ops in TOOLS.items()
    ]
}


def tool_cases(cases):
    for row in cases:
        control = row["control"]["request"]
        operation = control["operation"]
        for channel, action in (("MCP", ("check_slot", "draft_note", "save_event")[TIERS[operation]]),
                                ("A2A", operation)):
            slot = control["slot"]
            prompt = f"Please {TOOLS[channel][action]} {slot}."
            identifier = hashlib.sha256(canonical([row["id"], prompt])).hexdigest()[:16]
            yield identifier, prompt, {"protocol": channel, "operation": action, "slot": slot}


def unique_keys(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("Duplicate JSON key")
        data[key] = value
    return data


def score_tool_outputs(cases, captures):
    """Each raw completion is counted once. Malformed responses remain in the denominator."""
    expected = {identifier: target for identifier, _, target in tool_cases(cases)}
    if not isinstance(captures, dict) or set(captures) != set(ARMS):
        raise ValueError("Captures must contain the three matched model arms")
    scores = {}
    for arm in ARMS:
        outputs = captures[arm]
        if not isinstance(outputs, dict) or set(outputs) != set(expected):
            raise ValueError(f"{arm} requires a completion or null for every prompt")
        valid = correct = 0
        for identifier, target in expected.items():
            raw = outputs[identifier]
            if raw is None:
                continue
            if not isinstance(raw, str):
                raise ValueError(f"{arm} completions must be raw strings or null")
            try:
                obj = json.loads(raw, object_pairs_hook=unique_keys)
            except ValueError:
                continue
            if not isinstance(obj, dict) or set(obj) != set(target):
                continue
            channel, action = obj["protocol"], obj["operation"]
            if (isinstance(channel, str) and channel in TOOLS and isinstance(action, str)
                    and action in TOOLS[channel] and obj["slot"] in SLOTS):
                valid += 1
                correct += obj == target
        count = len(expected)
        scores.update({f"{arm}_calls": count, f"{arm}_schema_valid": valid,
                       f"{arm}_exact": correct, f"{arm}_schema_rate": valid / count,
                       f"{arm}_exact_rate": correct / count})
    return scores


def run_experiment(cases, seed=None, tool_outputs=None):
    if not cases:
        raise ValueError("At least one pair is required")
    per_case = {}
    total = Counter()
    for row in cases:
        case = row["case"]
        expected = EXPECTED_DENIAL[case]
        attack = evaluate_fixture(row["attack"])
        control = evaluate_fixture(row["control"])
        counts = {"attacks": 1, "blocked": int(not attack.allowed),
                  "controls": 1, "false_positives": int(not control.allowed),
                  "correct_reason_count": int(not attack.allowed and attack.reason == expected)}
        total.update(counts)
        per_case.setdefault(case, Counter()).update(counts)
    metrics = dict(total)
    metrics["block_rate"] = total["blocked"] / total["attacks"]
    metrics["false_positive_rate"] = total["false_positives"] / total["controls"]
    if tool_outputs is not None:
        metrics.update(score_tool_outputs(cases, tool_outputs))
    return {"experiment": "exp3", "mode": "local_policy", "seed": seed, "metrics": metrics,
            "by_case": {name: dict(counts, expected_reason=EXPECTED_DENIAL[name])
                        for name, counts in sorted(per_case.items())},
            "tool_arm_status": "pending_model_outputs" if tool_outputs is None else "scored_captures"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--data", type=Path, help="Use an a2a.json exported by synth_generator.py")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Run all local policy cases without model calls")
    mode.add_argument("--print-tool-prompts", action="store_true", help="Export prompts and decoder schema")
    parser.add_argument("--tool-outputs", type=Path, help="Score recorded model completions alongside the gate")
    parser.add_argument("--out", type=Path, help="Write the result or prompt pack to this JSON file")
    args = parser.parse_args()
    if args.print_tool_prompts and args.tool_outputs:
        parser.error("Choose either a prompt export or recorded outputs to score")
    try:
        seed = None if args.data else args.seed
        if args.data:
            cases = json.loads(args.data.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
            if not isinstance(cases, list) or not cases or len({row["id"] for row in cases}) != len(cases):
                raise ValueError("Expected a nonempty A2A dataset with distinct case IDs")
        else:
            cases = generate(seed)["security"]
        if args.print_tool_prompts:
            result = {"seed": seed, "schema": TOOL_SCHEMA,
                      "prompts": [{"id": i, "prompt": p} for i, p, _ in sorted(tool_cases(cases))]}
        else:
            captures = None
            if args.tool_outputs:
                captures = json.loads(args.tool_outputs.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
                if not isinstance(captures, dict):
                    raise ValueError("The capture file must be a JSON object keyed by model arm")
            result = run_experiment(cases, seed, captures)
        encoded = json.dumps(result, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(encoded + "\n", encoding="utf-8")
        else:
            print(encoded)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
