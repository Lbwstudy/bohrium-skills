"""Validate evidence references and execute directed edge queries on a local graph."""

import argparse
import json
from pathlib import Path


def index_rows(rows, label):
    indexed = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key.strip() or key in indexed:
            raise ValueError(f"{label}: empty, invalid or duplicate ID {key!r}")
        indexed[key] = row
    return indexed


def execute(graph, queries):
    sources = index_rows(graph["sources"], "sources")
    evidence = index_rows(graph["evidence"], "evidence")
    nodes = index_rows(graph["nodes"], "nodes")
    edges = index_rows(graph["edges"], "edges")
    if len(sources) < 2:
        raise ValueError("two independently identified sources are required")

    for item in evidence.values():
        if item["source_id"] not in sources:
            raise ValueError(f"unknown source in evidence {item['id']}")
        for key in ("paragraph_id", "quote"):
            if not isinstance(item[key], str) or not item[key].strip():
                raise ValueError(f"missing {key} in evidence {item['id']}")
    for record in [*nodes.values(), *edges.values()]:
        refs = record["evidence"]
        if not isinstance(refs, list) or not refs or any(ref not in evidence for ref in refs):
            raise ValueError(f"missing or invalid evidence for {record['id']}")
    for edge in edges.values():
        if edge["subject"] not in nodes or edge["object"] not in nodes:
            raise ValueError(f"unknown endpoint on edge {edge['id']}")
        if not isinstance(edge["predicate"], str) or not edge["predicate"].strip():
            raise ValueError(f"missing predicate on edge {edge['id']}")

    represented = {evidence[ref]["source_id"] for node in nodes.values() for ref in node["evidence"]}
    if set(sources) - represented:
        raise ValueError("a source has no evidence-backed node")

    indexed_queries = index_rows(queries, "queries")
    signatures = set()
    results = []
    for query in indexed_queries.values():
        question = query["question"]
        filters = query["filters"]
        allowed = {"subject", "predicate", "object", "source_id"}
        if not isinstance(question, str) or not question.strip():
            raise ValueError(f"missing question in {query['id']}")
        if not isinstance(filters, dict) or not filters or set(filters) - allowed:
            raise ValueError(f"invalid filters in {query['id']}")
        if any(not isinstance(value, str) or not value.strip() for value in filters.values()):
            raise ValueError(f"empty or invalid filter in {query['id']}")
        signature = tuple(sorted(filters.items()))
        if signature in signatures:
            raise ValueError(f"duplicate filters in {query['id']}")
        signatures.add(signature)
        edge_ids, node_ids, evidence_ids = set(), set(), set()
        for edge in edges.values():
            if any(edge[key] != value for key, value in filters.items() if key != "source_id"):
                continue
            matching_refs = [
                ref for ref in edge["evidence"]
                if "source_id" not in filters or evidence[ref]["source_id"] == filters["source_id"]
            ]
            if matching_refs:
                edge_ids.add(edge["id"])
                node_ids.update((edge["subject"], edge["object"]))
                evidence_ids.update(matching_refs)
        results.append({
            "id": query["id"],
            "question": question,
            "filters": filters,
            "status": "matched" if edge_ids else "undetermined",
            "edge_ids": sorted(edge_ids),
            "node_ids": sorted(node_ids),
            "evidence_ids": sorted(evidence_ids),
        })
    if len(results) < 3:
        raise ValueError("at least three distinct queries are required")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path)
    parser.add_argument("queries", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        graph = json.loads(args.graph.read_text(encoding="utf-8"))
        queries = json.loads(args.queries.read_text(encoding="utf-8"))
        results = execute(graph, queries)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Graph query failed: {error}\n")


if __name__ == "__main__":
    main()
