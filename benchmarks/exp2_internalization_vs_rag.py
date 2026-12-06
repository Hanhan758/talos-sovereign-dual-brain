"""Measure full and hot-only SQLite FTS5 retrieval on identical synthetic QA."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

if __package__:
    from .synth_generator import generate
else:
    from synth_generator import generate


WORD = re.compile(r"\w+")
TOKEN = re.compile(r"\w+|[^\w\s]")
STOP = frozenset("a an at did does for how in many of the which".split())


def match_expression(question):
    terms = dict.fromkeys(word for word in WORD.findall(question.lower()) if word not in STOP)
    return " OR ".join(f'"{term}"' for term in terms)


def measure_index(corpus, qa, k=3):
    """Measure a compact search-only DB. Text for returned rowids lives in corpus."""
    if k < 1:
        raise ValueError("top-k must be positive")
    documents = list(corpus)
    by_kind = {kind: {"queries": 0, "hits": 0, "context_tokens": 0} for kind in ("hot", "cold")}
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA page_size=4096")
        db.execute("CREATE VIRTUAL TABLE docs USING fts5(text, content='', tokenize='unicode61')")
        db.executemany("INSERT INTO docs(rowid, text) VALUES (?, ?)",
                       ((i, doc["text"]) for i, doc in enumerate(documents, 1)))
        db.execute("INSERT INTO docs(docs) VALUES ('optimize')")
        db.commit()
        db.execute("VACUUM")
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        for item in qa:
            group = by_kind[item["kind"]]
            expr = match_expression(item["question"])
            rows = db.execute("SELECT rowid FROM docs WHERE docs MATCH ? "
                              "ORDER BY bm25(docs), rowid LIMIT ?", (expr, k)) if expr else ()
            hits = [documents[rowid - 1] for (rowid,) in rows]
            group["queries"] += 1
            group["hits"] += any(doc["id"] == item["evidence_id"] for doc in hits)
            group["context_tokens"] += sum(len(TOKEN.findall(doc["text"])) for doc in hits)

    total = {name: sum(group[name] for group in by_kind.values())
             for name in ("queries", "hits", "context_tokens")}
    for group in [total, *by_kind.values()]:
        n = group["queries"]
        group["recall_at_k"] = group["hits"] / n if n else None
        group["precision_at_k"] = group["hits"] / (n * k) if n else None
    return {**total, "page_count": pages, "page_size": page_size, "index_bytes": pages * page_size,
            "documents": len(documents), "by_kind": by_kind}


def relative_saving(full, hot):
    return 1 - hot / full if full else None


def evaluate(corpus, qa, k=3):
    """Both arms receive every question. No model or oracle supplies a cold answer."""
    full = measure_index(corpus, qa, k)
    hot = measure_index([d for d in corpus if d["kind"] == "hot"], qa, k)
    metrics = {}
    for arm, result in (("full", full), ("hot", hot)):
        for key in ("index_bytes", "recall_at_k", "precision_at_k", "context_tokens"):
            metrics[f"{arm}_{key}"] = result[key]
        for kind, group in result["by_kind"].items():
            metrics[f"{arm}_{kind}_qa_recall_at_k"] = group["recall_at_k"]
    metrics["index_reduction"] = relative_saving(full["index_bytes"], hot["index_bytes"])
    metrics["context_token_compression"] = relative_saving(full["context_tokens"], hot["context_tokens"])
    return {
        "experiment": "exp2", "mode": "local-fts5", "metrics": metrics, "full": full, "hot": hot,
        "top_k": k, "sqlite_version": sqlite3.sqlite_version,
        "index_scope": "Compacted contentless FTS5 database pages including catalog and index metadata.",
        "context_unit": "Retrieved text only; one Unicode word or punctuation mark per proxy token.",
        "precision_denominator": "k per query, including unfilled ranks; one relevant document per query.",
        "model_results": "Pending Track 2: CPT, closed-book cold QA and end-to-end numeric accuracy.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Run both real FTS5 arms without model inference.")
    parser.add_argument("--seed", type=int, default=42, help="Used when generating the corpus in memory.")
    parser.add_argument("--data", type=Path, help="Evaluate a memory.json exported by synth_generator.py.")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--out", type=Path, help="Also save the JSON report to this file.")
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be positive")
    data = json.loads(args.data.read_text(encoding="utf-8")) if args.data else generate(args.seed)
    try:
        report = evaluate(data["corpus"], data["qa"], args.top_k)
    except sqlite3.OperationalError as error:
        parser.exit(1, f"SQLite retrieval failed ({error}); use Python linked to SQLite with FTS5.\n")
    report["seed"] = None if args.data else args.seed
    payload = json.dumps(report, sort_keys=True, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
