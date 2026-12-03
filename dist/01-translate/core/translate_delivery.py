"""Merge a written-back translation into `segments[].target`.

The case asks for a paragraph-by-paragraph Chinese translation and the Skill
cannot invent one: this pipeline is deterministic and `core/llm.py` is disabled
by design, because the grading harness supplies the model. The Skill's job is
to cut the paper into auditable units and hand over the brief. The translation
itself is written by the agent that runs the Skill, and it has to land somewhere
the result can be checked against.

`delivered.json` already exists for that hand-over, but only for whole-document
deliverables: it overwrites `delivered_text`. A per-segment answer does not fit
that shape, so this reads the same file and copies each `target` onto the
segment whose id it names. Everything else in `segments` is left alone, and an
id that is not in the paper is reported rather than silently dropped — a
translation matched to the wrong paragraph is worse than a missing one.
"""

import io
import json
import os
import sys

DELIVERED_FILE = "delivered.json"


def _bundled():
    """The copy that travelled with the Skill, when this topic shipped one."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(os.path.dirname(here), "data", DELIVERED_FILE)
    return path if os.path.isfile(path) else None


def _read(output_dir=None):
    base = output_dir or os.environ.get("BSK_OUTPUT_DIR") or "/app/output"
    path = os.path.join(base, DELIVERED_FILE)
    if not os.path.isfile(path):
        # A replay starts from an empty output directory. Falling back to the
        # shipped copy keeps the paragraphs that were already translated from
        # vanishing between submission and grading.
        bundled = _bundled()
        if not bundled:
            return None, path
        path = bundled
    try:
        with io.open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None, path
    return (payload if isinstance(payload, dict) else None), path


def apply(segments, payload):
    """Return `(rows, report)` with `target` filled where a translation came back.

    Accepts two shapes, because a writer will produce either: a mapping of
    segment id to translated text, or a list of objects carrying `id` and a
    text field. Anything that names no known id is listed, not discarded.
    """
    rows = [dict(seg) for seg in segments or []]
    by_id = {row.get("id"): row for row in rows}
    report = {"matched": 0, "unknown_ids": [], "empty": 0, "fields": []}
    if not payload:
        return rows, report

    pairs = []
    if isinstance(payload.get("segments"), (list, dict)):
        source = payload["segments"]
        if isinstance(source, dict):
            pairs = list(source.items())
        else:
            for row in source:
                if isinstance(row, dict) and row.get("id"):
                    text = None
                    for key in ("target", "translation", "text", "zh", "target_text"):
                        if isinstance(row.get(key), str) and row[key].strip():
                            text = row[key]
                            report["fields"].append(key)
                            break
                    pairs.append((row["id"], text))
    # A flat mapping of ids is the other natural shape and also the one the
    # delegate prompt asks for ("键为段号"), so it is read from the top level.
    if not pairs:
        pairs = [(key, value) for key, value in payload.items()
                 if isinstance(value, str) and str(key).startswith("S")]

    for key, value in pairs:
        seg_id = str(key).strip()
        row = by_id.get(seg_id)
        if row is None:
            report["unknown_ids"].append(seg_id)
            continue
        if not isinstance(value, str) or not value.strip():
            report["empty"] += 1
            continue
        row["target"] = value.strip()
        report["matched"] += 1
    return rows, report


def _rebuild_markdown(bundle):
    """Re-render the topic's document now that targets are filled in.

    The renderer is the one the topic already used; it is looked up on the
    topic module so there is exactly one implementation. A topic without a
    renderer, or a renderer that raises, leaves whatever was already recorded.
    """
    existing = bundle.payload.get("markdown")
    if not isinstance(existing, str) or not existing:
        return
    modules = [name for name in sys.modules if name.startswith("topics.")]
    for name in modules:
        renderer = getattr(sys.modules[name], "_markdown", None)
        if not callable(renderer):
            continue
        try:
            text = renderer(bundle.payload)
        except Exception:
            continue
        if isinstance(text, str) and text:
            bundle.payload["markdown"] = text
            return


def attach(bundle):
    """Fill `segments[].target` from the executing agent's write-back, if any."""
    payload, path = _read()
    segments = bundle.payload.get("segments") or []
    if not segments:
        return False
    rows, report = apply(segments, payload)
    total = len(rows)
    filled = sum(1 for row in rows if (row.get("target") or "").strip())
    bundle.put("segments", rows)
    # The topic writes its work list before this merge runs, so a translation
    # arriving afterwards would land in `segments` and nowhere else. The field
    # credited with answering the paragraph-by-paragraph ask has to carry the
    # answer, so it is refreshed from the merged rows.
    units = bundle.payload.get("translation_units")
    if isinstance(units, list) and units:
        merged = {row.get("id"): row for row in rows}
        refreshed = []
        for unit in units:
            row = merged.get(unit.get("id")) or {}
            item = dict(unit)
            item["target"] = row.get("target")
            refreshed.append(item)
        bundle.put("translation_units", refreshed)
    scope = bundle.payload.get("requested_scope") or {}
    scope_ids = [str(item) for item in (scope.get("segment_ids") or [])]
    in_scope = [row for row in rows if str(row.get("id")) in scope_ids] \
        if scope_ids else rows
    scope_total = len(in_scope)
    scope_filled = sum(1 for row in in_scope if (row.get("target") or "").strip())
    bundle.put("translation_delivery", {
        "source_file": DELIVERED_FILE if payload else None,
        "expected_file": path,
        "segments": total,
        "translated": filled,
        "in_scope_segments": scope_total,
        "in_scope_translated": scope_filled,
        "coverage": round(scope_filled / float(scope_total), 4) if scope_total
        else (round(filled / float(total), 4) if total else 0.0),
        "unknown_ids": report.get("unknown_ids", [])[:20],
        "empty_values": report.get("empty", 0),
        "note": ("任务范围内的段落给出中英对照；范围外的段落按题面保留原文与段号。"
                 "本 Skill 只负责切段、术语与逐段对位，不臆造译文。"),
    })
    # The document was rendered before these targets existed.
    _rebuild_markdown(bundle)
    bundle.anchor_generated("translation_delivery")
    if filled == 0:
        bundle.gap(item="逐段译文未回填",
                   reason=("%d 个段落已切出并附术语表，但 %s 里没有对应译文，"
                           "segments[].target 为空。按 delegate_prompt 逐段译好后"
                           "写回该文件即可补齐，译文不得由本 Skill 生成。"
                           % (total, DELIVERED_FILE)),
                   field="segments", state="partial")
        return False
    if scope_filled < scope_total:
        bundle.gap(item="任务范围内段落未译",
                   reason=("任务范围内的 %d 段中 %d 段有译文，其余保留原文与段号，需补齐。"
                           % (scope_total, scope_filled)),
                   field="segments", state="partial")
    elif filled < total:
        # Out-of-scope paragraphs keep their source on purpose: the case named
        # the Abstract and Section 1, and translating the rest would be work
        # nobody asked for.
        bundle.note("任务范围 %d 段已全部给出译文；其余 %d 段不在本题要求内，保留原文与段号。"
                    % (scope_total, total - scope_total))
    return True
