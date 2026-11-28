"""Bench intake enqueues routine and paired post-repair rechecks."""
from core.errors import DomainError
from core.jobs import enqueue
from domain import box_ledger, control_store, fold_store, quarantine_store


def _queue(conn, reading_id):
    job = enqueue(conn, "analyze_fold", {"reading_id": reading_id})
    reading = fold_store.bind_job(conn, reading_id, job["id"])
    return {"reading": reading, "job": job}


def _add_recheck(conn, asset, case, fields, username):
    """Add one operator's reading of the fold the repair round is measured at.

    The first reading fixes the round's fold, advances the physical counter and
    freezes the reference snapshot; the peer reading records the same fold with
    that same snapshot and never advances the counter again.
    """
    cycle = fields["cycle_no"]
    if case["recheck_cycle"] is None:
        if cycle <= asset["fold_count"]:
            raise DomainError(409, "a new recheck round must advance the physical fold count")
        if control_store.size(conn, asset["format"]) < control_store.MIN_BASELINE:
            raise DomainError(409, "not enough control folds for the registered format")
        slot = 1
        baseline_codes = control_store.codes(conn, asset["format"])
    else:
        if cycle != case["recheck_cycle"]:
            raise DomainError(409, "a recheck round must measure the same fold for both operators")
        readings = fold_store.peers(conn, asset["id"], cycle)
        if len(readings) >= 2:
            raise DomainError(409, "this fold already has two recheck readings")
        slot = 2
        baseline_codes = readings[0]["baseline_codes"]
    reading = fold_store.add(
        conn, asset, case["id"], fields, username,
        baseline_codes=baseline_codes, pair_slot=slot,
    )
    if slot == 1:
        quarantine_store.set_recheck_cycle(conn, case["id"], cycle)
    box_ledger.change(conn, asset["id"], "rechecking")
    return reading


def submit(conn, box_id, fields, username, recheck=False):
    asset = box_ledger.box(conn, box_id, lock=True)
    if recheck:
        box_ledger.require(asset, "repair", "rechecking")
        disposition = quarantine_store.current(conn, box_id)
        if disposition is None:
            raise DomainError(409, "no open quarantine case to recheck")
        reading = _add_recheck(conn, asset, disposition, fields, username)
    else:
        box_ledger.require(asset, "awaiting_test", "eligible")
        if control_store.size(conn, asset["format"]) < control_store.MIN_BASELINE:
            raise DomainError(409, "not enough control folds for the registered format")
        reading = fold_store.add(conn, asset, None, fields, username)
        box_ledger.change(conn, box_id, "testing")
    return _queue(conn, reading["id"])


def retry(conn, reading_id):
    initial = fold_store.get(conn, reading_id)
    asset = box_ledger.box(conn, initial["box_id"], lock=True)
    box_ledger.require(asset, "testing", "rechecking")
    record = fold_store.get(conn, reading_id)
    job = conn.execute("SELECT status FROM jobs WHERE id = %s", (record["job_id"],)).fetchone()
    if asset["fold_count"] != record["cycle_no"] or not job or job["status"] != "failed":
        raise DomainError(409, "only the current failed worker request may be retried")
    return _queue(conn, reading_id)
