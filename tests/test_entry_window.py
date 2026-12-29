"""Server-authoritative entry and resume on an isolated Core + PostgreSQL stack."""
from datetime import datetime, timedelta, timezone
import unittest

from contract_client import AI_KEY, request
from exam_fixture import ExamFixture


def utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class EntryWindowTests(ExamFixture):
    def create(self, window, elapsed=8, status=201):
        start = datetime.now(timezone.utc) - timedelta(minutes=elapsed)
        actual, exam = request("/api/Exams", "POST", {
            "title": "Entry window", "durationMinutes": 60, "entryWindowMinutes": window,
            "scheduledStartTime": start.isoformat(), "lobbyMinutes": 10,
            "questions": [{"text": "Private prompt", "options": ["Yes", "No"], "correctIndex": 0, "points": 1}],
        }, self.teacher)
        self.assertEqual(actual, status, exam)
        return exam

    def catalog(self, student):
        status, exams = request("/api/Exams", token=self.students[student][1])
        self.assertEqual(status, 200, exams)
        return {e["id"]: e for e in exams}

    def lobby(self, student):
        path = f"/api/internal/lobby/{self.exam['id']}?studentId={self.students[student][0]}"
        return request(path, "POST", extra_headers={"X-Api-Key": AI_KEY})[0]

    def test_bounds_waiting_room_and_fixed_default(self):
        for window in (-1, 181, 1.5):
            self.create(window, status=400)
        self.assertEqual(self.exam["entryWindowMinutes"], 0)
        self.assertEqual(self.exam["scheduledEndTime"], self.exam["entryClosesUtc"])
        self.exam = self.create(180, elapsed=-5)
        self.assertEqual(self.lobby(0), 200)
        self.assertEqual(self.start()[0], 409)
        self.exam = self.create(15, elapsed=16)
        self.assertNotIn(self.exam["id"], self.catalog(0))
        self.assertEqual(self.start()[0], 409)

    def test_entry_closes_for_new_students_without_shortening_an_active_attempt(self):
        self.exam = self.create(15)
        exam_id = self.exam["id"]
        card = self.catalog(0)[exam_id]
        self.assertEqual(card["questions"], [])
        self.assertEqual(card["questionCount"], 1)
        self.assertEqual(utc(card["entryClosesUtc"]) - utc(card["scheduledStartTime"]), timedelta(minutes=15))
        self.assertEqual(utc(card["scheduledEndTime"]) - utc(card["entryClosesUtc"]), timedelta(minutes=60))
        status, first = self.start()
        self.assertEqual(status, 200, first)
        self.assertEqual(utc(first["deadlineUtc"]) - utc(first["startTime"]), timedelta(minutes=60))
        self.assertIsNone(self.catalog(1)[exam_id].get("activeDeadlineUtc"))
        status, snapshot = request(f"/api/Exams/{exam_id}", token=self.students[0][1])
        self.assertEqual(status, 200, snapshot)
        self.assertEqual(snapshot["entryWindowMinutes"], 15)

        # Move only the fixture schedule back past both entry and the original fixed bell.
        self.execute_fixture_sql(f"""UPDATE "Exams" SET "ScheduledStartTime"=NOW()-INTERVAL '65 minutes'
                                    WHERE "Id"={int(exam_id)}""")
        self.assertNotIn(exam_id, self.catalog(1))
        self.assertEqual(self.lobby(1), 404)
        self.assertEqual(self.start(1)[0], 409)
        self.assertEqual(self.lobby(0), 200)
        self.assertEqual(self.catalog(0)[exam_id]["activeDeadlineUtc"], first["deadlineUtc"])
        status, active = request("/api/Exams/active-summary", token=self.teacher)
        self.assertEqual(status, 200, active)
        live = next(x for x in active if x["id"] == exam_id)
        self.assertEqual(live["activeAttempts"], 1)
        self.assertEqual(live["entryWindowMinutes"], 15)
        self.assertEqual(utc(live["entryClosesUtc"]) - utc(live["scheduledStartTime"]), timedelta(minutes=15))
        status, resumed = self.start()
        self.assertEqual(status, 200, resumed)
        for key in ("id", "startTime", "deadlineUtc"):
            self.assertEqual(resumed[key], first[key])


if __name__ == "__main__":
    unittest.main(verbosity=2)
