# S1 Task 1 — Independent Verification (run by session operator, clean env)

Time: 2026-11-24 ~10:19 (WSL local), after workflow wf_1a033ca4c2614617ad54ee1f752508fe COMPLETED in 247.1s.

Method: deliverables copied from evidence (task1_software/8e0dc810e15b4c00a5a4915d5999d7ab/)
into a CLEAN directory /tmp/s1t1_verify (no agent state), executed with the project venv python.

## 1. test_all.py (agent-authored test suite)
Result: **PASS** — 24 checks PASS, "FAILURES: none", exit code 0.
Covers: seed rooms, end<=start rejection, bad hour, first booking, overlap
tail/head/contained/enclosing prevention, adjacent half-open allowed, busy-room
exclusion from availability, free-slot computation, cancelled excluded from
active list, room free again after cancel, double-cancel rejected, rebook freed
slot, per-room/per-user filters, unknown room/booking id, empty filter.

## 2. demo.py (agent-authored demo)
Result: **PASS**, exit 0. Double-book attempt rejected with correct message;
cancel leaves active list empty; freed slot re-bookable (id 2).
Confirmed the agent-disclosed cosmetic bug: final listing prints a raw
sqlite3.Row instead of a formatted line.

## 3. Manual CLI smoke (operator-written, not agent code)
```
booking.py --db manual.db book --room "Boardroom A" --date 2026-12-01 --start 14:00 --end 15:00 --booker tester
  -> Booked #1
booking.py --db manual.db book ... 14:30-15:30 --booker other
  -> ERROR: Double-booking prevented ... rc=2 (correct rejection)
booking.py --db manual.db availability --date 2026-12-01 --start 14:00 --end 16:00
  -> Boardroom A excluded; 3 free rooms listed (correct)
booking.py --db manual.db cancel 1
  -> Cancelled #1, "Slot is free again."
booking.py --db manual.db bookings --all
  -> record retained with status=cancelled (no stale/lost records)
```

## Verdict
Functional requirements (check availability / book / cancel / no double bookings /
records updated after cancellation): **VERIFIED PASS by independent execution**.

Gap (honestly flagged by the synthesis node itself, confirmed by directory listing):
README/USAGE.md was NOT persisted to the workspace — the usage_guide node produced
the full guide text but exhausted its 12-round tool budget before writing the file.
Usage instructions DO appear in the final report text. Task graded
**COMPLETED with documented gap** (no standalone usage-doc file).

Note: all 4 agent tasks hit the 12-round budget (tool_budget_exhausted); the
per-task budget was NOT raised during testing per acceptance rules.
