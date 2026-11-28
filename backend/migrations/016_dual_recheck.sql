-- Post-repair rechecks are measured twice on the same fold: one reading per
-- operator, both keyed to the same cycle. The physical fold counter advances
-- only once, so a fold can now hold two readings instead of one.
ALTER TABLE fold_readings DROP CONSTRAINT IF EXISTS fold_readings_box_id_cycle_no_key;

-- Slot 1 is the first operator to measure the fold (and the only reading that
-- advances the physical counter); slot 2 is the peer reading of the same fold.
-- Routine, non-recheck readings keep a NULL slot and stay single per fold.
ALTER TABLE fold_readings ADD COLUMN pair_slot smallint CHECK (pair_slot IN (1, 2));
CREATE UNIQUE INDEX one_single_reading_per_cycle
    ON fold_readings(box_id, cycle_no) WHERE pair_slot IS NULL;
CREATE UNIQUE INDEX one_recheck_reading_per_slot
    ON fold_readings(box_id, cycle_no, pair_slot) WHERE pair_slot IS NOT NULL;

-- Baseline sample codes captured when the first reading of a recheck fold is
-- registered. Both readings of the pair are graded against this same-format
-- snapshot, even if more reference samples were added in between.
ALTER TABLE fold_readings ADD COLUMN baseline_codes text[];

-- The fold cycle the current repair round is being rechecked at. Set by the
-- first reading of the round and cleared when a new repair starts, so a round
-- cannot be measured at two different folds.
ALTER TABLE quarantine_cases ADD COLUMN recheck_cycle integer;

-- A completed pair whose model verdicts disagree waits for an explicit
-- reviewer decision instead of being signed off automatically.
ALTER TABLE quarantine_cases
    ADD COLUMN recheck_review_required boolean NOT NULL DEFAULT false;
ALTER TABLE quarantine_cases
    ADD COLUMN review_decision text
        CHECK (review_decision IN ('released', 'returned_to_isolation'));
ALTER TABLE quarantine_cases ADD COLUMN reviewed_by text;
ALTER TABLE quarantine_cases ADD COLUMN reviewed_at timestamptz;
ALTER TABLE quarantine_cases ADD COLUMN review_note text;
