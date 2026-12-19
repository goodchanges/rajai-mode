from copy import deepcopy

from app.models import Alert, Meeting, TranscriptLine, User
from app.store.base import apply_fields


class MemoryStore:
    def __init__(self) -> None:
        self._meetings: dict[str, Meeting] = {}
        self._transcripts: dict[str, dict[int, TranscriptLine]] = {}
        self._alerts: dict[str, dict[str, Alert]] = {}
        self._users: dict[str, User] = {}

    async def create_meeting(self, meeting: Meeting) -> Meeting:
        self._meetings[meeting.meeting_id] = deepcopy(meeting)
        return meeting

    async def get_meeting(self, meeting_id: str) -> Meeting | None:
        return deepcopy(self._meetings.get(meeting_id))

    async def list_meetings(self, user_id: str) -> list[Meeting]:
        meetings = [deepcopy(m) for m in self._meetings.values() if m.user_id == user_id]
        return sorted(meetings, key=lambda m: m.created_at, reverse=True)

    async def update_meeting(self, meeting_id: str, **fields: object) -> Meeting | None:
        meeting = self._meetings.get(meeting_id)
        if meeting is None:
            return None
        updated = apply_fields(meeting, fields)
        self._meetings[meeting_id] = deepcopy(updated)
        return updated

    async def append_transcript_lines(self, lines: list[TranscriptLine]) -> None:
        for line in lines:
            self._transcripts.setdefault(line.meeting_id, {})[line.seq] = deepcopy(line)

    async def get_transcript(
        self, meeting_id: str, after_seq: int = -1, limit: int = 500
    ) -> list[TranscriptLine]:
        if limit < 1:
            raise ValueError("limit must be positive")
        lines = self._transcripts.get(meeting_id, {})
        page = sorted(seq for seq in lines if seq > after_seq)[:limit]
        return [deepcopy(lines[seq]) for seq in page]

    async def put_alert(self, alert: Alert) -> None:
        self._alerts.setdefault(alert.meeting_id, {})[alert.alert_id] = deepcopy(alert)

    async def get_alert(self, meeting_id: str, alert_id: str) -> Alert | None:
        return deepcopy(self._alerts.get(meeting_id, {}).get(alert_id))

    async def list_alerts(self, meeting_id: str) -> list[Alert]:
        alerts = self._alerts.get(meeting_id, {})
        return [deepcopy(alerts[key]) for key in sorted(alerts)]

    async def count_alerts(self, meeting_id: str) -> int:
        return len(self._alerts.get(meeting_id, {}))

    async def update_alert(self, meeting_id: str, alert_id: str, **fields: object) -> Alert | None:
        alert = self._alerts.get(meeting_id, {}).get(alert_id)
        if alert is None:
            return None
        updated = apply_fields(alert, fields)
        self._alerts[meeting_id][alert_id] = deepcopy(updated)
        return updated

    async def get_user(self, user_id: str) -> User:
        return deepcopy(self._users.get(user_id)) or User(user_id=user_id)

    async def put_user(self, user: User) -> None:
        self._users[user.user_id] = User.model_validate(user.model_dump())
