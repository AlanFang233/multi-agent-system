"""Real HTTP behavior of the repaired booking and dashboard demo."""

import httpx
import pytest

from agent_ecosystem.coordinator import create_app

web = pytest.importorskip("demo_results.scenario_1.web",
                          reason="meeting-room demo backend is not part of this checkout")


async def test_live_booking_dashboard_and_cancellation(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "DATA_FILE", tmp_path / "rooms.json")
    app = create_app(service=object())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        page = await client.get("/midtest/demo/meeting-room")
        assert page.status_code == 200
        assert "Check available rooms" in page.text

        day = "2026-12-15"
        state_url = f"/midtest/demo/meeting-room/state?start={day}&end={day}"
        initial = (await client.get(state_url)).json()
        assert len(initial["rooms"]) == 4
        assert all(row["bookings"] == 0 for row in initial["report"]["rooms"])
        room = initial["rooms"][0]["id"]
        window = {"date": day, "start": "09:00", "end": "10:00"}

        available = await client.get("/midtest/demo/meeting-room/availability",
                                     params={"day": day, "start": "09:00", "end": "10:00"})
        assert room in {r["id"] for r in available.json()["free_rooms"]}

        booked = await client.post("/midtest/demo/meeting-room/book",
                                   json={**window, "room": room, "organizer": "Demo"})
        assert booked.status_code == 200
        booking_id = booked.json()["id"]
        conflict = await client.post("/midtest/demo/meeting-room/book",
                                     json={**window, "room": room, "organizer": "Other"})
        assert conflict.status_code == 400
        assert "Double booking" in conflict.json()["error"]

        report = (await client.get(state_url)).json()["report"]
        assert report["total_bookings"] == 1
        assert len(report["rooms"]) == 4
        assert sum(row["reserved_hours"] for row in report["rooms"]) == 1.0
        assert sum(row["bookings"] == 0 for row in report["rooms"]) == 3

        cancelled = await client.post("/midtest/demo/meeting-room/cancel",
                                      json={"booking_id": booking_id})
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        after = (await client.get(state_url)).json()["report"]
        assert after["cancellations"]["cancelled"] == 1
        assert sum(row["reserved_hours"] for row in after["rooms"]) == 0
        available_again = await client.get("/midtest/demo/meeting-room/availability",
                                           params={"day": day, "start": "09:00", "end": "10:00"})
        assert room in {r["id"] for r in available_again.json()["free_rooms"]}


async def test_bad_range_and_invalid_booking_do_not_change_store(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "DATA_FILE", tmp_path / "rooms.json")
    app = create_app(service=object())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        assert (await client.get("/midtest/demo/meeting-room/state",
                                 params={"start": "2026-12-16", "end": "2026-12-15"})).status_code == 400
        assert (await client.post("/midtest/demo/meeting-room/book", json={
            "room": "UNKNOWN", "organizer": "Demo", "date": "2026-12-15",
            "start": "09:00", "end": "10:00"})).status_code == 400
        state = (await client.get("/midtest/demo/meeting-room/state",
                                  params={"start": "2026-12-15", "end": "2026-12-15"})).json()
        assert state["bookings"] == []
