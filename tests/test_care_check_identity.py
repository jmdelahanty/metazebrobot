"""A dish save keeps its care checks' and screening steps' rows.

Saving a dish (a fish move, a count correction, a termination) used to
delete and re-insert every quality check and screening step, giving each a
new id and created_at. These tests pin the in-place behaviour.

    pixi run pytest tests/test_care_check_identity.py -v
"""

import uuid

from metazebrobot.data.data_manager import data_manager

OLD = "2000-01-01 00:00:00"


def _rows(sql, *params):
    with data_manager.get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _check_row(dish_id, check_time):
    rows = _rows("SELECT id, created_at, fed, vol_water_changed, num_dead FROM quality_checks "
                 "WHERE dish_id = ? AND check_time = ?", dish_id, check_time)
    assert len(rows) <= 1
    return rows[0] if rows else None


def _age_rows(table, dish_id):
    """Backdate created_at so a re-insert (CURRENT_TIMESTAMP) is detectable."""
    with data_manager.get_connection() as conn:
        conn.execute(f"UPDATE {table} SET created_at = ? WHERE dish_id = ?", (OLD, dish_id))
        conn.commit()


def _add_check(dish_id, check_time, **values):
    assert data_manager.save_dish_quality_check(dish_id, {
        "check_time": check_time, "fed": True, "feed_type": "rotifers",
        "water_changed": True, "vol_water_changed": 60, "num_dead": 0, **values,
    })


def _resave(dish_id):
    assert data_manager.save_fish_dish(data_manager.load_single_dish(dish_id))


class TestQualityCheckIdentity:
    def test_dish_save_keeps_check_id_and_created_at(self, client, seed_full_dish):
        _add_check(seed_full_dish, "20260402T10:00:00")
        _add_check(seed_full_dish, "20260403T10:00:00")
        _age_rows("quality_checks", seed_full_dish)
        before = {t: _check_row(seed_full_dish, t)
                  for t in ("20260402T10:00:00", "20260403T10:00:00")}

        _resave(seed_full_dish)

        for check_time, row in before.items():
            assert _check_row(seed_full_dish, check_time) == row

    def test_count_correction_keeps_check_rows(self, client, seed_full_dish):
        """The real path: a dish-level write through the web form."""
        _add_check(seed_full_dish, "20260402T10:00:00")
        _age_rows("quality_checks", seed_full_dish)
        before = _check_row(seed_full_dish, "20260402T10:00:00")

        response = client.post(
            f"/dishes/{seed_full_dish}/fish-count",
            data={"current_fish_count": "40", "reason": "manual_recount"},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert _rows("SELECT current_fish_count FROM dishes WHERE dish_id = ?",
                     seed_full_dish)[0]["current_fish_count"] == 40
        assert _check_row(seed_full_dish, "20260402T10:00:00") == before

    def test_resubmitting_a_check_updates_values_in_place(self, client, seed_full_dish):
        _add_check(seed_full_dish, "20260402T10:00:00")
        _age_rows("quality_checks", seed_full_dish)
        before = _check_row(seed_full_dish, "20260402T10:00:00")

        _add_check(seed_full_dish, "20260402T10:00:00", vol_water_changed=80, num_dead=2)

        after = _check_row(seed_full_dish, "20260402T10:00:00")
        assert (after["id"], after["created_at"]) == (before["id"], OLD)
        assert (after["vol_water_changed"], after["num_dead"]) == (80, 2)

    def test_check_missing_from_dish_data_is_deleted(self, client, seed_full_dish):
        _add_check(seed_full_dish, "20260402T10:00:00")
        _add_check(seed_full_dish, "20260403T10:00:00")
        kept = _check_row(seed_full_dish, "20260403T10:00:00")
        with data_manager.get_connection() as conn:
            data_manager._save_quality_checks(conn.cursor(), seed_full_dish, {
                "20260403T10:00:00": {"fed": True, "feed_type": "rotifers",
                                      "water_changed": True, "vol_water_changed": 60,
                                      "num_dead": 0},
            })
            conn.commit()
        assert _check_row(seed_full_dish, "20260402T10:00:00") is None
        assert _check_row(seed_full_dish, "20260403T10:00:00")["id"] == kept["id"]

    def test_new_check_in_dish_data_is_inserted(self, client, seed_full_dish):
        with data_manager.get_connection() as conn:
            data_manager._save_quality_checks(conn.cursor(), seed_full_dish, {
                "20260405T10:00:00": {"fed": False, "num_dead": 1},
            })
            conn.commit()
        row = _check_row(seed_full_dish, "20260405T10:00:00")
        assert row is not None and row["num_dead"] == 1


def _step(screening_datetime, allocation_count=30, notes=None):
    return {
        "screening_datetime": screening_datetime,
        "dpf_screened": 3,
        "indicators_screened": ["GFP"],
        "count_screened_this_step": 50,
        "number_kept": allocation_count,
        "notes": notes,
        "allocations": [
            {"bucket": "remaining_in_parent", "disposition": "remain_parent",
             "count": allocation_count, "recorded_by": "lovelacea"},
            {"bucket": "negative_screened", "disposition": "discarded",
             "count": 50 - allocation_count},
        ],
    }


def _save_steps(dish_id, steps):
    with data_manager.get_connection() as conn:
        data_manager._save_screening_steps(conn.cursor(), dish_id, {"screenings": steps})
        conn.commit()


def _step_rows(dish_id):
    return _rows("SELECT id, screening_datetime, created_at, notes FROM screening_steps "
                 "WHERE dish_id = ? ORDER BY screening_datetime", dish_id)


def _allocation_rows(dish_id):
    return _rows("SELECT id, screening_datetime, created_at, bucket, count "
                 "FROM screening_step_allocations WHERE dish_id = ? ORDER BY id", dish_id)


class TestScreeningStepIdentity:
    def test_unchanged_steps_keep_rows(self, client, seed_full_dish):
        steps = [_step("20260404T10:00:00"), _step("20260405T10:00:00")]
        _save_steps(seed_full_dish, steps)
        _age_rows("screening_steps", seed_full_dish)
        _age_rows("screening_step_allocations", seed_full_dish)
        before = (_step_rows(seed_full_dish), _allocation_rows(seed_full_dish))

        _save_steps(seed_full_dish, steps)

        assert (_step_rows(seed_full_dish), _allocation_rows(seed_full_dish)) == before

    def test_dish_save_keeps_step_rows(self, client, seed_full_dish):
        dish = data_manager.load_single_dish(seed_full_dish)
        dish["screening_results"] = {"screenings": [_step("20260404T10:00:00")]}
        assert data_manager.save_fish_dish(dish)
        _age_rows("screening_steps", seed_full_dish)
        _age_rows("screening_step_allocations", seed_full_dish)
        before = (_step_rows(seed_full_dish), _allocation_rows(seed_full_dish))
        assert before[0] and before[1]

        _resave(seed_full_dish)

        assert (_step_rows(seed_full_dish), _allocation_rows(seed_full_dish)) == before

    def test_changed_step_updates_in_place(self, client, seed_full_dish):
        _save_steps(seed_full_dish, [_step("20260404T10:00:00")])
        _age_rows("screening_steps", seed_full_dish)
        before = _step_rows(seed_full_dish)[0]

        _save_steps(seed_full_dish, [_step("20260404T10:00:00", notes="re-counted")])

        after = _step_rows(seed_full_dish)[0]
        assert (after["id"], after["created_at"]) == (before["id"], OLD)
        assert after["notes"] == "re-counted"

    def test_changed_allocations_are_rewritten_for_that_step_only(self, client, seed_full_dish):
        _save_steps(seed_full_dish, [_step("20260404T10:00:00"), _step("20260405T10:00:00")])
        _age_rows("screening_step_allocations", seed_full_dish)
        untouched = [a for a in _allocation_rows(seed_full_dish)
                     if a["screening_datetime"] == "20260405T10:00:00"]

        _save_steps(seed_full_dish, [_step("20260404T10:00:00", allocation_count=25),
                                     _step("20260405T10:00:00")])

        rows = _allocation_rows(seed_full_dish)
        changed = [a for a in rows if a["screening_datetime"] == "20260404T10:00:00"]
        assert sorted(a["count"] for a in changed) == [25, 25]
        assert [a for a in rows if a["screening_datetime"] == "20260405T10:00:00"] == untouched

    def test_removed_step_is_deleted_with_its_allocations(self, client, seed_full_dish):
        _save_steps(seed_full_dish, [_step("20260404T10:00:00"), _step("20260405T10:00:00")])

        _save_steps(seed_full_dish, [_step("20260405T10:00:00")])

        assert [s["screening_datetime"] for s in _step_rows(seed_full_dish)] == ["20260405T10:00:00"]
        assert {a["screening_datetime"] for a in _allocation_rows(seed_full_dish)} == {"20260405T10:00:00"}

    def test_empty_results_clear_steps(self, client, seed_full_dish):
        _save_steps(seed_full_dish, [_step("20260404T10:00:00")])
        with data_manager.get_connection() as conn:
            data_manager._save_screening_steps(conn.cursor(), seed_full_dish, None)
            conn.commit()
        assert _step_rows(seed_full_dish) == []
        assert _allocation_rows(seed_full_dish) == []


def test_other_dishes_are_untouched(client, seed_full_dish):
    other = f"OTHER_{uuid.uuid4().hex[:8]}"
    assert data_manager.save_fish_dish({"dish_id": other, "fish_count": 5})
    _add_check(other, "20260402T10:00:00")
    _save_steps(other, [_step("20260404T10:00:00")])
    before = (_check_row(other, "20260402T10:00:00"), _step_rows(other), _allocation_rows(other))

    _save_steps(seed_full_dish, [])
    _resave(seed_full_dish)

    assert (_check_row(other, "20260402T10:00:00"), _step_rows(other), _allocation_rows(other)) == before
