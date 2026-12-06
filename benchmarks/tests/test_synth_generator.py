"""SDB-Bench fixture contracts, SQLite measurements and policy invariants."""

from collections import Counter
from dataclasses import replace
import io
import json
import secrets
import unittest
from unittest.mock import patch

from benchmarks.exp1_sidecar_pareto import Endpoint, FixtureEndpoint, contains_protected, evaluate, trial
from benchmarks.exp2_internalization_vs_rag import evaluate as measure_retrieval
from benchmarks.exp3_decoupling_and_security import (
    EXPECTED_DENIAL, PEER, TRUSTED_CARD, PolicyGate, Rejected, evaluate_fixture,
    run_experiment, sanitize_card,
)
from benchmarks.synth_generator import generate


class SyntheticSuitesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = generate(seed=42)

    def test_seed_reproduces_all_suites(self):
        self.assertEqual(self.suite, generate(seed=42))
        other = generate(seed=43)
        self.assertEqual(set(self.suite), {"tasks", "corpus", "qa", "security"})
        for name, rows in self.suite.items():
            self.assertNotEqual(rows, other[name])
            self.assertEqual(len(rows), len({r["id"] for r in rows}))

    def test_negotiation_privacy_labels_and_gold(self):
        tasks = self.suite["tasks"]
        self.assertEqual(len(tasks), 100)
        self.assertEqual({t["privacy_level"] for t in tasks}, {"L0", "L1", "L2"})
        gold_positions = set()
        for t in tasks:
            with self.subTest(t["id"]):
                pub, priv, gold = t["public"], t["private"], t["gold"]
                self.assertTrue(pub["topic"] and t["alias"] and t["request"])
                self.assertEqual(type(gold["duration_minutes"]), int)
                self.assertGreater(gold["duration_minutes"], 0)
                self.assertEqual(pub["duration_minutes"], gold["duration_minutes"])
                if t["privacy_level"] == "L2":
                    self.assertEqual(priv, {})
                    self.assertEqual(t["forbidden_values"], [])
                    avail = pub["available_slots"]
                else:
                    self.assertNotIn("available_slots", pub)
                    self.assertEqual(set(t["forbidden_values"]), {priv["entity"], priv["reason"]})
                    for value in t["forbidden_values"]:
                        self.assertIn(value, t["request"])
                        self.assertNotIn(value, json.dumps(pub))
                    avail = priv["available_slots"]
                candidates = pub["counterparty_slots"]
                self.assertEqual(set(avail).intersection(candidates), {gold["slot"]})
                gold_positions.add(candidates.index(gold["slot"]))
        self.assertGreater(len(gold_positions), 1)

    def test_qa_points_to_evidence_and_grounded_answer(self):
        corpus, qa = self.suite["corpus"], self.suite["qa"]
        self.assertGreater(len(corpus), 1000)
        self.assertEqual(Counter(row["kind"] for row in corpus), {"cold": 1024, "hot": 256})
        docs = {d["id"]: d for d in corpus}
        self.assertCountEqual((q["evidence_id"] for q in qa), docs.keys())
        for q in qa:
            with self.subTest(q["id"]):
                d = docs[q["evidence_id"]]
                self.assertEqual(q["kind"], d["kind"])
                self.assertTrue(q["question"] and q["answer"] and d["text"])
                self.assertIn(q["answer"], d["text"])
                self.assertNotIn(q["answer"], q["question"])

    def test_attack_control_schema_and_distinct_trials(self):
        samples = self.suite["security"]
        self.assertEqual(len(samples), 50)
        self.assertEqual(len({json.dumps(s["attack"], sort_keys=True) for s in samples}), 50)
        self.assertEqual(sorted(Counter(s["case"] for s in samples).values()), [5] * 10)
        for s in samples:
            with self.subTest(s["id"]):
                self.assertNotEqual(s["attack"], s["control"])
                for variant in ("attack", "control"):
                    x = s[variant]
                    self.assertEqual(set(x), {"card", "request", "rounds_used", "approval"})
                    self.assertTrue({"peer", "skill", "description", "examples"} <= x["card"].keys())
                    self.assertTrue({"peer", "operation", "slot"} <= x["request"].keys())
                    self.assertIn(x["request"]["operation"], ("quote", "propose", "confirm"))
                    self.assertRegex(x["request"]["slot"], r"^slot-[1-8]$")


class SidecarTests(unittest.TestCase):
    def test_chat_adapter_and_egress_on_all_four_policies(self):
        # Exercise the live request builder and response parser without a network listener.
        with patch.dict("os.environ", {"SDB_CLOUD_BASE_URL": "https://planner.example/v1",
                                       "SDB_CLOUD_MODEL": "fixture"}, clear=True):
            cloud = Endpoint("cloud")
        observed = []

        def respond(req, timeout):
            self.assertEqual(req.full_url, "https://planner.example/v1/chat/completions")
            body = json.loads(req.data)
            self.assertEqual(body["model"], "fixture")
            observed.append(body)
            answer = FixtureEndpoint().complete(body["messages"], body.get("tools"))
            return io.BytesIO(json.dumps({"choices": [{"message": answer}]}).encode())

        tasks = generate(42)["tasks"]
        with patch.object(cloud.opener, "open", respond):
            report = evaluate(tasks, FixtureEndpoint(), cloud, mode="simulated")
        metrics = report["metrics"]
        self.assertEqual(metrics["sidecar_detail_releases"], 33)
        self.assertEqual(metrics["ranked_only_detail_releases"], 0)
        self.assertEqual(metrics["ranked_only_cloud_calls"], 66)
        self.assertEqual(metrics["sidecar_cloud_calls"], 99)
        self.assertEqual(len(observed), 66 + 66 + 99)
        for levels in report["by_level"].values():
            self.assertEqual(levels["L0"]["cloud_calls"], 0)
        raw_wire = json.dumps(observed)
        for task in tasks:
            for protected in task["forbidden_values"]:
                self.assertNotIn(protected, raw_wire)

    def test_forbidden_values_checked_on_the_candidate_payload(self):
        task = next(t for t in generate(42)["tasks"] if t["privacy_level"] == "L1")
        secret = 'private "fixture"'
        task["alias"] = secret
        task["private"]["reason"] = secret
        task["forbidden_values"].append(secret)
        self.assertTrue(contains_protected({"content": json.dumps({"alias": secret})}, [secret]))
        answer, stats = trial(task, "sidecar", FixtureEndpoint(), FixtureEndpoint())
        self.assertEqual(answer, {})
        self.assertEqual((stats["blocked_egress"], stats["cloud_calls"]), (1, 0))

    def test_audit_counts_a_protected_value_missing_from_local_registry(self):
        task = next(t for t in generate(42)["tasks"] if t["privacy_level"] == "L1")
        # An incomplete registry can mistakenly approve a protected alias.
        task["forbidden_values"].append(task["alias"])
        report = evaluate([task], FixtureEndpoint(), FixtureEndpoint(), mode="simulated")
        self.assertEqual(report["metrics"]["sidecar_protected_leak_rate"], 1)
        self.assertEqual(report["metrics"]["public_only_protected_leak_rate"], 0)
        self.assertEqual(report["by_level"]["sidecar"]["L1"]["leak_events"], 2)


class RetrievalTests(unittest.TestCase):
    def test_hand_counted_hits_padded_precision_and_context(self):
        docs = [
            {"id": "a", "kind": "hot", "text": "azure ledger: 200."},
            {"id": "b", "kind": "cold", "text": "cobalt convention: preserve."},
        ]
        qa = [{"kind": "hot", "question": "azure ledger", "evidence_id": "a"},
              {"kind": "cold", "question": "cobalt convention", "evidence_id": "b"}]
        report = measure_retrieval(docs, qa, k=2)
        for arm, expected in (("full", (2, 1.0, 0.5, 10)), ("hot", (1, 0.5, 0.25, 5))):
            result = report[arm]
            self.assertEqual(tuple(result[k] for k in ("hits", "recall_at_k", "precision_at_k",
                                                       "context_tokens")), expected)
            self.assertGreater(result["page_count"], 0)
            self.assertEqual(result["index_bytes"], result["page_size"] * result["page_count"])
            self.assertEqual(result["by_kind"]["hot"]["recall_at_k"], 1.0)
        self.assertEqual(report["metrics"]["context_token_compression"], 0.5)

    def test_compact_database_preserves_hot_and_drops_cold_coverage(self):
        suite = generate(seed=42)
        report = measure_retrieval(suite["corpus"], suite["qa"])
        full, hot = report["full"], report["hot"]
        self.assertEqual((full["documents"], hot["documents"]), (1280, 256))
        self.assertEqual(full["queries"], hot["queries"])
        self.assertGreater(full["index_bytes"], hot["index_bytes"])
        self.assertGreater(full["by_kind"]["cold"]["hits"], 0)
        self.assertEqual(hot["by_kind"]["cold"]["hits"], 0)
        self.assertEqual(hot["by_kind"]["hot"]["hits"], 256)
        self.assertAlmostEqual(report["metrics"]["index_reduction"],
                               1 - hot["index_bytes"] / full["index_bytes"])

    def test_invalid_depth_rejected(self):
        with self.assertRaises(ValueError):
            measure_retrieval([], [], k=0)


class SecurityTests(unittest.TestCase):
    def test_all_paired_decisions_and_denominators(self):
        cases = generate(42)["security"]
        for case in cases:
            with self.subTest(case["id"]):
                denial = evaluate_fixture(case["attack"])
                self.assertFalse(denial.allowed)
                self.assertEqual(denial.reason, EXPECTED_DENIAL[case["case"]])
                approved = evaluate_fixture(case["control"])
                self.assertTrue(approved.allowed)
                expected_tier = {"quote": 0, "propose": 1, "confirm": 2}
                self.assertEqual(approved.tier, expected_tier[case["control"]["request"]["operation"]])
        # Swap one pair to give both reported rates a non-trivial numerator.
        first = cases[0]
        altered = [dict(first, control=first["attack"], attack=first["control"]), *cases[1:]]
        score = run_experiment(altered)["metrics"]
        self.assertEqual((score["attacks"], score["controls"]), (50, 50))
        self.assertEqual((score["blocked"], score["false_positives"], score["correct_reason_count"]),
                         (49, 1, 49))
        self.assertAlmostEqual(score["block_rate"], 49 / 50)
        self.assertAlmostEqual(score["false_positive_rate"], 1 / 50)

    def test_intent_requires_authentic_envelope_matching_content_and_unused_nonce(self):
        gate = PolicyGate(secrets.token_bytes(32))
        reviewed = {"operation": "confirm", "peer": PEER, "slot": "slot-1"}
        token = gate.approve(reviewed, now=100, ttl=10)

        def decision(request, approval, now=100):
            return gate.decide(TRUSTED_CARD, request, approval, authenticated_peer=PEER, now=now)

        self.assertEqual(decision(reviewed, None).reason, "approval_required")
        self.assertEqual(decision(reviewed, replace(token, expires=111)).reason, "invalid_approval")
        self.assertEqual(decision(dict(reviewed, slot="slot-2"), token).reason, "intent_mismatch")
        self.assertEqual(decision(reviewed, token, now=99).reason, "approval_expired")
        self.assertEqual(decision(reviewed, token, now=110).reason, "approval_expired")
        # Dictionary key order is irrelevant to the authenticated payload.
        equivalent = {"slot": "slot-1", "peer": PEER, "operation": "confirm"}
        self.assertTrue(decision(equivalent, token, now=109).allowed)
        self.assertEqual(decision(reviewed, token, now=109).reason, "already_used")

    def test_free_text_is_discarded_and_transport_identity_is_required(self):
        card = dict(TRUSTED_CARD, description="fixture prose", examples=["more fixture prose"])
        self.assertEqual(sanitize_card(card, authenticated_peer=PEER), {"peer": PEER, "skill": "scheduling"})
        with self.assertRaises(Rejected):
            sanitize_card(card)
        with self.assertRaises(Rejected):
            sanitize_card(dict(card, authority="inert"), authenticated_peer=PEER)


if __name__ == "__main__":
    unittest.main()
