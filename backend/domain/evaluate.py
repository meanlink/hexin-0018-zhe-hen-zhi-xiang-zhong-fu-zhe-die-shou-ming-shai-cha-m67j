"""Atomic scoring updates the fold record, quarantine and equipment state together."""
from core.errors import DomainError
from domain import (
    anomaly, box_ledger, control_store, fold_store, quarantine_store, recheck, station_limits,
)


def reading_result(conn, reading_id):
    initial = fold_store.get(conn, reading_id)
    asset = box_ledger.box(conn, initial["box_id"], lock=True)
    reading = fold_store.get(conn, reading_id)
    if reading["case_id"]:
        box_ledger.require(asset, "rechecking")
    else:
        box_ledger.require(asset, "testing")
    if reading["cycle_no"] != asset["fold_count"]:
        raise DomainError(409, "this fold no longer matches the physical box counter")
    if reading["case_id"]:
        samples = control_store.reference_by_codes(conn, reading["baseline_codes"])
    else:
        samples = control_store.reference(conn, asset["format"])
    if len(samples) < control_store.MIN_BASELINE:
        raise DomainError(409, "insufficient historical folds for this box format")
    score, signature = anomaly.calculate(samples, reading)
    flags = station_limits.measure_flags(asset["format"], reading)
    if score >= anomaly.ANOMALY_SCORE:
        flags.append("shape_outlier")
    graded = fold_store.grade(conn, reading_id, score, flags, signature, len(samples))

    if reading["case_id"]:
        return _recheck_result(conn, asset, graded)
    case = None
    next_state = "isolated" if flags else "eligible"
    if flags:
        case = quarantine_store.open_case(conn, asset)
    box_ledger.change(conn, asset["id"], next_state)
    return _result(asset, graded, next_state, case)


def _recheck_result(conn, asset, graded):
    case = quarantine_store.get(conn, graded["case_id"])
    pair = recheck.pair_readings(conn, case)
    if not recheck.complete(pair):
        box_ledger.change(conn, asset["id"], "rechecking")
        return {**_result(asset, graded, "rechecking", case), "pair_complete": False}
    state, review = recheck.settle(conn, asset, case, pair)
    return {
        **_result(asset, graded, state, case),
        "pair_complete": True,
        "review_required": review,
    }


def _result(asset, graded, status, case):
    return {
        "reading_id": graded["id"],
        "box_id": asset["id"],
        "score": graded["score"],
        "flags": graded["flags"],
        "baseline_digest": graded["baseline_digest"],
        "verdict": graded["verdict"],
        "box_status": status,
        "case_id": case["id"] if case else None,
        "rack": case["rack"] if case else None,
    }
