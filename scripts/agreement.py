"""Agreement of complete predicted label sets; no probability calibration.

Missing predictions must be omitted by the caller. A single available prediction
cannot establish agreement. The selected model counts as one of the voters.
"""
from collections import Counter


def select_prediction_runs(records, variants):
    """Select the first available variant, then vote within that variant only.

    Returns model -> exercise -> set, and (model, exercise) -> variant. Explicit
    variant priority avoids mixing different prompts while attributing their
    combined prediction to only one of them. Ties are resolved lexicographically.
    """
    variants = list(dict.fromkeys(variants))
    priority = {v: i for i, v in enumerate(variants)}
    grouped = {}
    for record in records:
        if not record.get("parsed_ok", True) or not record.get("prediction"):
            continue
        if record["prompt_variant"] not in priority:
            continue
        key = (record["model"], record["exercise_id"])
        grouped.setdefault(key, []).append(record)
    predictions, sources = {}, {}
    for (model, eid), records in grouped.items():
        variant = min((r["prompt_variant"] for r in records), key=priority.get)
        selected = [r for r in records if r["prompt_variant"] == variant]
        runs = [r.get("run", 1) for r in selected]
        if len(set(runs)) != len(runs):
            raise ValueError(f"Duplicate run identity: {model}, {eid}, {variant}")
        counts = Counter(label for r in selected for label in set(r["prediction"]))
        labels = {label for label, n in counts.items() if n > len(selected)/2}
        if not labels and counts:
            labels = {min(counts, key=lambda label: (-counts[label], label))}
        predictions.setdefault(model, {})[eid] = labels
        sources[(model, eid)] = variant
    return predictions, sources


def agreement_group(selected, votes):
    selected = set(selected)
    votes = [set(v) for v in votes]
    if not votes:
        return "sem_previsao"
    if len(votes) == 1:
        return "unico_modelo"
    if selected and all(v == selected for v in votes):
        return "unanime"
    counts = Counter(label for vote in votes for label in vote)
    majority = {label for label, n in counts.items() if n > len(votes) / 2}
    # Complete-set unanimity and label-wise majority are distinct quantities.
    if selected and selected <= majority:
        return "maioria"
    if selected & majority:
        return "parcial"
    return "minoria"
