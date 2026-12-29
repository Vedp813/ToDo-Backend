from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

# Use an isolated SQLite database for tests before importing the app
os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///./test_habitgrid.db"
os.environ["JWT_SECRET"] = "test-secret-key-at-least-32-bytes-long!"

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import Base, engine
from app.main import app, create_app


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def register_and_auth(client: TestClient, email: str = "alex@example.com") -> dict:
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "password123", "name": "Alex"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
        "refresh_token": data["refresh_token"],
        "user": data["user"],
    }


def test_health_and_auth_flow(client: TestClient):
    assert client.get("/health").json() == {"status": "healthy"}
    assert client.get("/api/v1/health").json() == {"status": "healthy"}

    auth = register_and_auth(client)
    me = client.get("/api/v1/auth/me", headers=auth["headers"])
    assert me.status_code == 200
    assert me.json()["email"] == "alex@example.com"

    # Login
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "alex@example.com", "password": "password123"},
    )
    assert login.status_code == 200
    assert "access_token" in login.json()

    # Wrong password rejected
    bad = client.post(
        "/api/v1/auth/login",
        json={"email": "alex@example.com", "password": "wrong"},
    )
    assert bad.status_code == 401

    # Refresh token
    refreshed = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": auth["refresh_token"]},
    )
    assert refreshed.status_code == 200
    assert "access_token" in refreshed.json()


def test_habits_crud_entries_and_stats(client: TestClient):
    auth = register_and_auth(client)
    headers = auth["headers"]

    created = client.post(
        "/api/v1/habits",
        headers=headers,
        json={
            "name": "Drink Water",
            "description": "Stay hydrated every day",
            "icon": "water_drop",
            "color": "#06B6D4",
            "tracking_type": "count",
            "habit_mode": "build",
            "target_value": 8,
            "unit": "glasses",
            "category": "Health",
        },
    )
    assert created.status_code == 201, created.text
    habit_id = created.json()["id"]

    today = date.today()
    for offset in range(3):
        d = (today - timedelta(days=offset)).isoformat()
        resp = client.put(
            f"/api/v1/habits/{habit_id}/entries",
            headers=headers,
            json={"date": d, "value": 8, "note": f"Felt great on day -{offset}"},
        )
        assert resp.status_code == 200

    stats = client.get(f"/api/v1/habits/{habit_id}/stats", headers=headers)
    assert stats.status_code == 200
    st = stats.json()
    assert st["current_streak"] == 3
    assert st["best_streak"] == 3
    assert st["total_completions"] == 3

    overview = client.get("/api/v1/stats/overview", headers=headers)
    assert overview.status_code == 200
    ov = overview.json()
    assert ov["active_habits"] == 1
    assert ov["today_completed"] == 1
    assert ov["today_rate"] == 100.0

    upd = client.patch(
        f"/api/v1/habits/{habit_id}",
        headers=headers,
        json={"is_archived": True},
    )
    assert upd.status_code == 200
    assert upd.json()["is_archived"] is True

    assert len(client.get("/api/v1/habits", headers=headers).json()) == 0
    assert len(client.get("/api/v1/habits?include_archived=true", headers=headers).json()) == 1

    del_resp = client.delete(f"/api/v1/habits/{habit_id}", headers=headers)
    assert del_resp.status_code == 204
    assert len(client.get("/api/v1/habits?include_archived=true", headers=headers).json()) == 0


def test_offline_first_sync_last_write_wins(client: TestClient):
    auth = register_and_auth(client, email="sync@example.com")
    headers = auth["headers"]
    now = datetime.now(timezone.utc)
    today_iso = date.today().isoformat()

    sync1 = client.post(
        "/api/v1/sync",
        headers=headers,
        json={
            "habits": [
                {
                    "id": "local-habit-1",
                    "name": "Morning Run",
                    "description": "5 km easy pace",
                    "icon": "directions_run",
                    "color": "#10B981",
                    "tracking_type": "measurement",
                    "habit_mode": "build",
                    "target_value": 5.0,
                    "unit": "km",
                    "frequency_type": "daily",
                    "frequency_target": 7,
                    "frequency_days": [1, 2, 3, 4, 5, 6, 7],
                    "category": "Fitness",
                    "sort_order": 0,
                    "is_archived": False,
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                },
                {
                    "id": "local-habit-2",
                    "name": "No Doomscrolling",
                    "description": "Avoid late-night feeds",
                    "icon": "block",
                    "color": "#F43F5E",
                    "tracking_type": "boolean",
                    "habit_mode": "quit",
                    "target_value": 1.0,
                    "unit": "",
                    "frequency_type": "daily",
                    "frequency_target": 7,
                    "frequency_days": [1, 2, 3, 4, 5, 6, 7],
                    "category": "Mind",
                    "sort_order": 1,
                    "is_archived": False,
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                },
            ],
            "entries": [
                {
                    "habit_id": "local-habit-1",
                    "date": today_iso,
                    "value": 5.2,
                    "note": "Crisp morning!",
                    "updated_at": now.isoformat(),
                }
            ],
        },
    )
    assert sync1.status_code == 200, sync1.text
    s1 = sync1.json()
    assert s1["merged_habits_count"] == 2
    assert s1["merged_entries_count"] == 1
    assert len(s1["habits"]) == 2

    older = now - timedelta(minutes=10)
    sync2 = client.post(
        "/api/v1/sync",
        headers=headers,
        json={
            "habits": [
                {
                    "id": "local-habit-1",
                    "name": "Stale Name",
                    "created_at": now.isoformat(),
                    "updated_at": older.isoformat(),
                }
            ],
            "entries": [],
        },
    )
    assert sync2.status_code == 200
    s2 = sync2.json()
    assert s2["merged_habits_count"] == 0
    h1 = next(h for h in s2["habits"] if h["id"] == "local-habit-1")
    assert h1["name"] == "Morning Run"

    newer = now + timedelta(minutes=5)
    sync3 = client.post(
        "/api/v1/sync",
        headers=headers,
        json={
            "habits": [
                {
                    "id": "local-habit-1",
                    "name": "Morning 5K Run",
                    "created_at": now.isoformat(),
                    "updated_at": newer.isoformat(),
                }
            ],
            "entries": [],
        },
    )
    assert sync3.status_code == 200
    h1_new = next(h for h in sync3.json()["habits"] if h["id"] == "local-habit-1")
    assert h1_new["name"] == "Morning 5K Run"


def test_schedule_aware_streaks_specific_days_and_weekly():
    from app.models import Habit, HabitEntry
    from app.services.stats import compute_habit_stats

    thu = date(2026, 12, 10)
    mwf = Habit(
        id="mwf",
        user_id="u1",
        name="Gym",
        tracking_type="boolean",
        habit_mode="build",
        target_value=1.0,
        frequency_type="specific_days",
        frequency_target=3,
        frequency_days="1,3,5",
        created_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    mwf.entries = [
        HabitEntry(id="e1", habit_id="mwf", user_id="u1", date="2026-12-04", value=1.0, entry_kind="progress"),
        HabitEntry(id="e2", habit_id="mwf", user_id="u1", date="2026-12-07", value=1.0, entry_kind="progress"),
        HabitEntry(id="e3", habit_id="mwf", user_id="u1", date="2026-12-09", value=1.0, entry_kind="progress"),
    ]
    st_mwf = compute_habit_stats(mwf, today=thu)
    assert st_mwf["current_streak"] == 3
    assert st_mwf["best_streak"] == 3
    assert st_mwf["completion_rate_30d"] == 100.0

    wed = date(2026, 12, 9)
    wk = Habit(
        id="wk",
        user_id="u1",
        name="Run",
        tracking_type="boolean",
        habit_mode="build",
        target_value=1.0,
        frequency_type="weekly",
        frequency_target=3,
        frequency_days="1,2,3,4,5,6,7",
        created_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )
    wk.entries = [
        HabitEntry(id="w1", habit_id="wk", user_id="u1", date="2026-11-30", value=1.0, entry_kind="progress"),
        HabitEntry(id="w2", habit_id="wk", user_id="u1", date="2026-12-02", value=1.0, entry_kind="progress"),
        HabitEntry(id="w3", habit_id="wk", user_id="u1", date="2026-12-04", value=1.0, entry_kind="progress"),
        HabitEntry(id="w4", habit_id="wk", user_id="u1", date="2026-12-07", value=1.0, entry_kind="progress"),
    ]
    st_wk = compute_habit_stats(wk, today=wed)
    assert st_wk["current_streak"] == 4
    assert st_wk["best_streak"] == 4


def test_cross_user_id_collision_and_oversized_note_sync(client: TestClient):
    user_a = register_and_auth(client, email="user_a@example.com")
    user_b = register_and_auth(client, email="user_b@example.com")
    now = datetime.now(timezone.utc).isoformat()
    today_iso = date.today().isoformat()

    shared_payload = {
        "habits": [
            {
                "id": "shared_backup_habit_1",
                "name": "Shared Template" + ("!" * 150),
                "description": "Desc " + ("x" * 300),
                "icon": "emoji:🔥",
                "color": "#FF6B4A",
                "created_at": now,
                "updated_at": now,
            }
        ],
        "entries": [
            {
                "id": f"shared_backup_habit_1_{today_iso}",
                "habit_id": "shared_backup_habit_1",
                "date": today_iso,
                "value": 1.0,
                "note": "Long reflection: " + ("a" * 2400),
                "updated_at": now,
            }
        ],
    }

    r_a = client.post("/api/v1/sync", headers=user_a["headers"], json=shared_payload)
    assert r_a.status_code == 200, r_a.text
    assert len(r_a.json()["habits"]) == 1

    r_b = client.post("/api/v1/sync", headers=user_b["headers"], json=shared_payload)
    assert r_b.status_code == 200, r_b.text
    b_habits = r_b.json()["habits"]
    assert len(b_habits) == 1
    assert b_habits[0]["id"] != "shared_backup_habit_1"
    assert b_habits[0]["icon"] == "emoji:🔥"
    assert len(b_habits[0]["entries"]) == 1
    assert len(b_habits[0]["entries"][0]["note"]) == 2000


def test_cors_rejects_evil_origin_and_prod_disables_openapi_docs():
    prod_settings = Settings(environment_override="production")
    prod_app = create_app(prod_settings)
    with TestClient(prod_app) as prod_client:
        # 1. Production /docs, /redoc, and /openapi.json MUST return 404
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/redoc").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404
        assert "docs" not in prod_client.get("/").json()

        # 2. Evil origin MUST NOT be reflected or receive allow-credentials: true
        evil_resp = prod_client.options(
            "/api/v1/sync",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert evil_resp.headers.get("access-control-allow-origin") != "https://evil.example.com"
        assert evil_resp.headers.get("access-control-allow-origin") != "*"
        assert evil_resp.headers.get("access-control-allow-credentials") != "true"

        # 3. Official domain is allowed without credentials reflection
        good_resp = prod_client.get(
            "/health",
            headers={"Origin": "https://todone.app"},
        )
        assert good_resp.status_code == 200
        assert good_resp.headers.get("access-control-allow-origin") == "https://todone.app"


def test_forgot_reset_password_and_delete_account_cascade(client: TestClient):
    auth = register_and_auth(client, email="lifecycle@example.com")
    headers = auth["headers"]

    # Create habit + entry to verify cascading permanent deletion
    created = client.post(
        "/api/v1/habits",
        headers=headers,
        json={"name": "Journal", "color": "#8B5CF6"},
    )
    assert created.status_code == 201
    hid = created.json()["id"]
    client.put(
        f"/api/v1/habits/{hid}/entries",
        headers=headers,
        json={"date": date.today().isoformat(), "value": 1.0},
    )

    # Forgot Password -> Reset Password flow
    forgot = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "lifecycle@example.com"},
    )
    assert forgot.status_code == 200
    reset_token = forgot.json()["reset_token"]
    assert reset_token

    reset_resp = client.post(
        "/api/v1/auth/reset-password",
        json={
            "email": "lifecycle@example.com",
            "reset_token": reset_token,
            "new_password": "brandNewPassword99",
        },
    )
    assert reset_resp.status_code == 200

    # Old password fails; new password succeeds
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "lifecycle@example.com", "password": "password123"},
        ).status_code
        == 401
    )
    relogin = client.post(
        "/api/v1/auth/login",
        json={"email": "lifecycle@example.com", "password": "brandNewPassword99"},
    )
    assert relogin.status_code == 200
    new_headers = {"Authorization": f"Bearer {relogin.json()['access_token']}"}

    # Permanent Account Deletion (Google Play Policy compliance)
    deleted = client.delete("/api/v1/auth/account", headers=new_headers)
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"

    # Existing tokens & refresh tokens are immediately rejected
    assert client.get("/api/v1/auth/me", headers=new_headers).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": auth["refresh_token"]},
        ).status_code
        == 401
    )


def test_hlc_cursor_delta_sync_and_clock_skew_clamping(client: TestClient):
    auth = register_and_auth(client, email="delta@example.com")
    headers = auth["headers"]
    now = datetime.now(timezone.utc)
    skewed_future = datetime(2030, 6, 15, 12, 0, tzinfo=timezone.utc)

    # Phone A pushes a habit with a wildly skewed year-2030 clock
    s1 = client.post(
        "/api/v1/sync",
        headers=headers,
        json={
            "cursor": "0",
            "upserted_habits": [
                {
                    "id": "h_delta_1",
                    "name": "Skewed Phone Name",
                    "color": "#10B981",
                    "created_at": now.isoformat(),
                    "updated_at": skewed_future.isoformat(),
                }
            ],
            "upserted_entries": [
                {
                    "habit_id": "h_delta_1",
                    "date": "2026-12-01",
                    "value": 1.0,
                    "entry_kind": "progress",
                    "updated_at": skewed_future.isoformat(),
                }
            ],
        },
    )
    assert s1.status_code == 200, s1.text
    d1 = s1.json()
    cursor1 = d1["next_cursor"]
    assert int(cursor1) >= 2
    assert len(d1["habits"]) == 1
    assert len(d1["entries"]) == 1

    # Verify year-2030 timestamp was clamped to server_now so Phone B with a real clock (+2s) wins!
    real_clock_edit = datetime.now(timezone.utc) + timedelta(seconds=2)
    s2 = client.post(
        "/api/v1/sync",
        headers=headers,
        json={
            "cursor": cursor1,
            "upserted_habits": [
                {
                    "id": "h_delta_1",
                    "name": "Accurate Phone B Edit",
                    "color": "#10B981",
                    "created_at": now.isoformat(),
                    "updated_at": real_clock_edit.isoformat(),
                }
            ],
            "upserted_entries": [],
        },
    )
    assert s2.status_code == 200
    d2 = s2.json()
    cursor2 = d2["next_cursor"]
    assert int(cursor2) > int(cursor1)
    # Delta response returns ONLY the 1 changed habit header and 0 historical entries!
    assert len(d2["habits"]) == 1
    assert d2["habits"][0]["name"] == "Accurate Phone B Edit"
    assert len(d2["entries"]) == 0

    # Polling again at cursor2 with no mutations transfers 0 rows!
    s3 = client.post(
        "/api/v1/sync",
        headers=headers,
        json={"cursor": cursor2, "upserted_habits": [], "upserted_entries": []},
    )
    assert s3.status_code == 200
    assert s3.json()["habits"] == []
    assert s3.json()["entries"] == []


def test_compassionate_streak_shield_and_verified_quit_stats():
    from app.models import Habit, HabitEntry
    from app.services.stats import compute_habit_stats, is_day_completed

    today = date(2026, 12, 10)
    # Build habit with day -3 done, day -2 SHIELD, day -1 done, today done -> streak = 3 completions bridged!
    shielded_habit = Habit(
        id="sh1",
        user_id="u1",
        name="Meditate",
        tracking_type="boolean",
        habit_mode="build",
        target_value=1.0,
        frequency_type="daily",
        frequency_target=7,
        frequency_days="1,2,3,4,5,6,7",
        created_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    shielded_habit.entries = [
        HabitEntry(id="s1", habit_id="sh1", user_id="u1", date="2026-12-07", value=1.0, entry_kind="progress"),
        HabitEntry(id="s2", habit_id="sh1", user_id="u1", date="2026-12-08", value=0.0, entry_kind="shield"),
        HabitEntry(id="s3", habit_id="sh1", user_id="u1", date="2026-12-09", value=1.0, entry_kind="progress"),
        HabitEntry(id="s4", habit_id="sh1", user_id="u1", date="2026-12-10", value=1.0, entry_kind="progress"),
    ]
    st = compute_habit_stats(shielded_habit, today=today)
    assert st["current_streak"] == 3
    assert st["best_streak"] == 3

    # Quit habit created today is NOT prematurely completed until Verified Clean is logged
    quit_habit = Habit(
        id="qh1",
        user_id="u1",
        name="No Sugar",
        tracking_type="boolean",
        habit_mode="quit",
        target_value=1.0,
        frequency_type="daily",
        frequency_target=7,
        frequency_days="1,2,3,4,5,6,7",
        created_at=datetime(2026, 12, 10, 13, 45, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 10, 13, 45, tzinfo=timezone.utc),
    )
    quit_habit.entries = []
    assert is_day_completed(quit_habit, None, today, today) is False
    verified_entry = HabitEntry(
        id="qv1",
        habit_id="qh1",
        user_id="u1",
        date="2026-12-10",
        value=0.0,
        entry_kind="progress",
    )
    assert is_day_completed(quit_habit, verified_entry, today, today) is True
