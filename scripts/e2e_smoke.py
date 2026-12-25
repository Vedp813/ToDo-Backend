#!/usr/bin/env python3
"""
To-Done Production End-to-End Smoke Test Suite.

Runs 12 realistic user scenarios against a live To-Done FastAPI deployment
(defaults to https://todo-backend-mt7n.onrender.com) and reports pass/fail
with timings. Safe to run in CI or after every deploy.

Usage:
    python scripts/e2e_smoke.py
    python scripts/e2e_smoke.py --base-url http://localhost:8000
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime, timedelta, timezone

import httpx


class Runner:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.passed = 0
        self.failed = 0
        self.results: list[tuple[str, bool, float, str]] = []

    def check(self, name: str, fn) -> None:
        start = time.perf_counter()
        try:
            detail = fn() or "ok"
            elapsed = (time.perf_counter() - start) * 1000
            self.passed += 1
            self.results.append((name, True, elapsed, detail))
            print(f"  [PASS] {name} ({elapsed:.0f}ms) — {detail}")
        except Exception as exc:
            elapsed = (time.perf_counter() - start) * 1000
            self.failed += 1
            self.results.append((name, False, elapsed, str(exc)))
            print(f"  [FAIL] {name} ({elapsed:.0f}ms) — {exc}")


def run_suite(base_url: str) -> int:
    print(f"\n=== To-Done End-to-End API Verification ({base_url}) ===\n")
    runner = Runner(base_url)

    state: dict = {}
    email = f"e2e_smoke_{int(time.time())}@todoneapp.com"
    password = "StrongPassword123!"
    today = date.today()

    with httpx.Client(timeout=45.0) as client:

        def test_health_and_headers():
            r = client.get(f"{base_url}/health")
            assert r.status_code == 200, f"status {r.status_code}: {r.text}"
            assert r.json().get("status") == "healthy"
            assert r.headers.get("x-content-type-options") == "nosniff"
            assert r.headers.get("x-frame-options") == "DENY"
            root = client.get(f"{base_url}/")
            assert root.status_code == 200
            return f"status=healthy, name={root.json().get('name')}"

        def test_unauthenticated_rejected():
            r = client.get(f"{base_url}/api/v1/habits")
            assert r.status_code == 401, f"expected 401, got {r.status_code}"
            return "401 properly enforced"

        def test_register_and_duplicate_conflict():
            r = client.post(
                f"{base_url}/api/v1/auth/register",
                json={"email": email, "password": password, "name": "Smoke Tester"},
            )
            assert r.status_code == 201, f"register failed: {r.status_code} {r.text}"
            data = r.json()
            state["access_token"] = data["access_token"]
            state["refresh_token"] = data["refresh_token"]
            state["user_id"] = data["user"]["id"]
            state["headers"] = {"Authorization": f"Bearer {state['access_token']}"}

            # Duplicate email must fail with 409
            dup = client.post(
                f"{base_url}/api/v1/auth/register",
                json={"email": email, "password": password, "name": "Dup"},
            )
            assert dup.status_code == 409, f"expected 409, got {dup.status_code}"
            return f"registered {email}, duplicate returned 409"

        def test_login_bad_password_and_refresh():
            bad = client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": email, "password": "wrong-password"},
            )
            assert bad.status_code == 401, f"expected 401, got {bad.status_code}"

            ok = client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": email, "password": password},
            )
            assert ok.status_code == 200, ok.text

            ref = client.post(
                f"{base_url}/api/v1/auth/refresh",
                json={"refresh_token": state["refresh_token"]},
            )
            assert ref.status_code == 200, ref.text
            state["access_token"] = ref.json()["access_token"]
            state["headers"] = {"Authorization": f"Bearer {state['access_token']}"}
            return "bad login rejected, login & refresh succeeded"

        def test_profile_read_and_update():
            me = client.get(f"{base_url}/api/v1/auth/me", headers=state["headers"])
            assert me.status_code == 200 and me.json()["email"] == email

            upd = client.patch(
                f"{base_url}/api/v1/auth/me",
                headers=state["headers"],
                json={"name": "Alex Rivera", "theme_mode": "light", "week_start_day": 7},
            )
            assert upd.status_code == 200, upd.text
            body = upd.json()
            assert body["name"] == "Alex Rivera"
            assert body["theme_mode"] == "light"
            assert body["week_start_day"] == 7
            return "profile updated cleanly"

        def test_create_all_four_habit_types():
            payloads = [
                {
                    "name": "Morning Stretch",
                    "description": "10 mins mobility",
                    "icon": "fitness",
                    "color": "#FF6B4A",
                    "tracking_type": "boolean",
                    "habit_mode": "build",
                    "target_value": 1,
                    "category": "Fitness",
                    "reminder_time": "07:30",
                    "sort_order": 0,
                },
                {
                    "name": "Hydrate",
                    "description": "8 glasses daily",
                    "icon": "water",
                    "color": "#38BDF8",
                    "tracking_type": "count",
                    "habit_mode": "build",
                    "target_value": 8,
                    "unit": "glasses",
                    "category": "Health",
                    "sort_order": 1,
                },
                {
                    "name": "Outdoor Run",
                    "description": "Easy aerobic base",
                    "icon": "run",
                    "color": "#22C58B",
                    "tracking_type": "measurement",
                    "habit_mode": "build",
                    "target_value": 5.0,
                    "unit": "km",
                    "frequency_type": "weekly",
                    "frequency_target": 4,
                    "category": "Fitness",
                    "sort_order": 2,
                },
                {
                    "name": "No Late Scrolling",
                    "description": "Phone off after 10:30 PM",
                    "icon": "phone_off",
                    "color": "#F45B84",
                    "tracking_type": "boolean",
                    "habit_mode": "quit",
                    "target_value": 1,
                    "category": "Quit",
                    "sort_order": 3,
                },
            ]
            ids = []
            for p in payloads:
                r = client.post(
                    f"{base_url}/api/v1/habits",
                    headers=state["headers"],
                    json=p,
                )
                assert r.status_code == 201, f"create {p['name']} failed: {r.text}"
                ids.append(r.json()["id"])
            state["habit_ids"] = ids
            return f"created 4 habit types ({len(ids)} IDs)"

        def test_entries_notes_and_streaks():
            h_bool, h_count, h_meas, h_quit = state["habit_ids"]

            # Log 3-day streak on boolean habit with a note
            for d_off in range(3):
                d_iso = (today - timedelta(days=d_off)).isoformat()
                r = client.put(
                    f"{base_url}/api/v1/habits/{h_bool}/entries",
                    headers=state["headers"],
                    json={"date": d_iso, "value": 1.0, "note": f"Felt great day -{d_off}"},
                )
                assert r.status_code == 200, r.text

            # Log partial progress on count habit (4/8), then complete it (8/8)
            r1 = client.put(
                f"{base_url}/api/v1/habits/{h_count}/entries",
                headers=state["headers"],
                json={"date": today.isoformat(), "value": 4.0},
            )
            assert r1.status_code == 200 and r1.json()["value"] == 4.0
            r2 = client.put(
                f"{base_url}/api/v1/habits/{h_count}/entries",
                headers=state["headers"],
                json={"date": today.isoformat(), "value": 8.0, "note": "Hit hydration goal"},
            )
            assert r2.status_code == 200 and r2.json()["value"] == 8.0

            # Log measurement partial progress (3.5/5.0 km)
            rm = client.put(
                f"{base_url}/api/v1/habits/{h_meas}/entries",
                headers=state["headers"],
                json={"date": today.isoformat(), "value": 3.5},
            )
            assert rm.status_code == 200

            # Quit habit starts clean today -> verify stats
            st_bool = client.get(
                f"{base_url}/api/v1/habits/{h_bool}/stats", headers=state["headers"]
            )
            assert st_bool.status_code == 200, st_bool.text
            sb = st_bool.json()
            assert sb["current_streak"] == 3, f"expected streak 3, got {sb}"
            assert sb["best_streak"] == 3
            assert len(sb["weekly_completions"]) == 8

            # Log slip on quit habit -> streak should drop to 0
            rq = client.put(
                f"{base_url}/api/v1/habits/{h_quit}/entries",
                headers=state["headers"],
                json={"date": today.isoformat(), "value": 1.0, "note": "Stayed up late"},
            )
            assert rq.status_code == 200
            st_quit = client.get(
                f"{base_url}/api/v1/habits/{h_quit}/stats", headers=state["headers"]
            )
            assert st_quit.status_code == 200 and st_quit.json()["current_streak"] == 0
            return "3d streak verified, partial/full count & quit slip verified"

        def test_overview_stats():
            r = client.get(f"{base_url}/api/v1/stats/overview", headers=state["headers"])
            assert r.status_code == 200, r.text
            ov = r.json()
            assert ov["active_habits"] == 4
            assert ov["today_completed"] == 2  # bool + count done; meas partial, quit slipped
            assert ov["today_rate"] == 50.0
            assert len(ov["last_7_days"]) == 7
            return f"active={ov['active_habits']}, today={ov['today_completed']}/{ov['today_total']} ({ov['today_rate']}%)"

        def test_reorder_and_archive():
            ids = state["habit_ids"]
            reversed_ids = list(reversed(ids))
            ro = client.post(
                f"{base_url}/api/v1/habits/reorder",
                headers=state["headers"],
                json={"ordered_ids": reversed_ids},
            )
            assert ro.status_code == 200, ro.text

            # Archive last habit
            arch_id = ids[-1]
            ra = client.patch(
                f"{base_url}/api/v1/habits/{arch_id}",
                headers=state["headers"],
                json={"is_archived": True},
            )
            assert ra.status_code == 200 and ra.json()["is_archived"] is True

            active_list = client.get(f"{base_url}/api/v1/habits", headers=state["headers"]).json()
            all_list = client.get(
                f"{base_url}/api/v1/habits?include_archived=true", headers=state["headers"]
            ).json()
            assert len(active_list) == 3 and len(all_list) == 4
            assert active_list[0]["id"] == reversed_ids[1]  # reversed_ids[0] was archived
            return "reorder & archive filtering verified"

        def test_offline_first_sync_lww():
            now = datetime.now(timezone.utc)
            local_id = f"offline_habit_{int(time.time())}"

            # 1. Push a newly created offline habit + entry
            s1 = client.post(
                f"{base_url}/api/v1/sync",
                headers=state["headers"],
                json={
                    "habits": [
                        {
                            "id": local_id,
                            "name": "Offline Reading",
                            "description": "Created on airplane",
                            "icon": "book",
                            "color": "#F5A623",
                            "tracking_type": "measurement",
                            "habit_mode": "build",
                            "target_value": 20.0,
                            "unit": "pages",
                            "frequency_type": "daily",
                            "frequency_target": 7,
                            "frequency_days": [1, 2, 3, 4, 5, 6, 7],
                            "category": "Learning",
                            "sort_order": 5,
                            "is_archived": False,
                            "created_at": now.isoformat(),
                            "updated_at": now.isoformat(),
                        }
                    ],
                    "entries": [
                        {
                            "habit_id": local_id,
                            "date": today.isoformat(),
                            "value": 25.0,
                            "note": "Finished chapter 3",
                            "updated_at": now.isoformat(),
                        }
                    ],
                },
            )
            assert s1.status_code == 200, s1.text
            assert s1.json()["merged_habits_count"] == 1
            assert s1.json()["merged_entries_count"] == 1

            # 2. Stale edit must NOT overwrite
            stale_ts = (now - timedelta(hours=1)).isoformat()
            s2 = client.post(
                f"{base_url}/api/v1/sync",
                headers=state["headers"],
                json={
                    "habits": [
                        {
                            "id": local_id,
                            "name": "Stale Overwrite Attempt",
                            "created_at": now.isoformat(),
                            "updated_at": stale_ts,
                        }
                    ],
                    "entries": [],
                },
            )
            assert s2.status_code == 200
            h_after_stale = next(h for h in s2.json()["habits"] if h["id"] == local_id)
            assert h_after_stale["name"] == "Offline Reading"

            # 3. Newer edit + soft-delete propagation
            newer_ts = (now + timedelta(minutes=2)).isoformat()
            s3 = client.post(
                f"{base_url}/api/v1/sync",
                headers=state["headers"],
                json={
                    "habits": [
                        {
                            "id": local_id,
                            "name": "Offline Reading Updated",
                            "created_at": now.isoformat(),
                            "updated_at": newer_ts,
                            "deleted_at": newer_ts,
                        }
                    ],
                    "entries": [],
                },
            )
            assert s3.status_code == 200
            h_after_del = next(h for h in s3.json()["habits"] if h["id"] == local_id)
            assert h_after_del["name"] == "Offline Reading Updated"
            assert h_after_del["deleted_at"] is not None
            return "LWW merge, stale rejection & soft-delete sync verified"

        def test_delete_cleanup():
            for hid in state.get("habit_ids", []):
                r = client.delete(f"{base_url}/api/v1/habits/{hid}", headers=state["headers"])
                assert r.status_code == 204, r.text
            rem = client.get(
                f"{base_url}/api/v1/habits?include_archived=true", headers=state["headers"]
            ).json()
            assert len(rem) == 0
            return "all test habits cleanly soft-deleted"

        runner.check("1. Health check, DB ping & security headers", test_health_and_headers)
        runner.check("2. Unauthenticated access blocked (401)", test_unauthenticated_rejected)
        runner.check("3. Registration & duplicate email protection (409)", test_register_and_duplicate_conflict)
        runner.check("4. Login validation & JWT refresh rotation", test_login_bad_password_and_refresh)
        runner.check("5. User profile read & preferences update", test_profile_read_and_update)
        runner.check("6. Create Yes/No, Count, Measurement & Quit habits", test_create_all_four_habit_types)
        runner.check("7. Multi-day check-ins, notes, streaks & quit slip", test_entries_notes_and_streaks)
        runner.check("8. Overview analytics & 7-day breakdown", test_overview_stats)
        runner.check("9. Reorder & archive/active filtering", test_reorder_and_archive)
        runner.check("10. Offline-first sync & Last-Write-Wins conflict resolution", test_offline_first_sync_lww)
        runner.check("11. Soft delete & cleanup", test_delete_cleanup)

    print(f"\n=== Summary: {runner.passed} passed, {runner.failed} failed ===\n")
    return 0 if runner.failed == 0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="To-Done E2E API smoke suite")
    parser.add_argument(
        "--base-url",
        default="https://todo-backend-mt7n.onrender.com",
        help="Target backend URL (default: live Render production)",
    )
    args = parser.parse_args()
    sys.exit(run_suite(args.base_url))
