from app.models import Meeting, User


def test_bot_name_is_always_derived_from_display_name() -> None:
    meeting = Meeting.model_validate(
        {"meeting_id": "m1", "display_name": "Sam", "bot_name": "Someone else"}
    )
    assert meeting.bot_name == "Sam (AI notetaker)"
    assert meeting.model_dump()["bot_name"] == meeting.bot_name


def test_feedback_keeps_only_the_latest_twenty_entries() -> None:
    entries = [{"rule": str(i), "quote": "Example", "reason": "Example"} for i in range(25)]
    assert User(recent_thumbs_down=entries).recent_thumbs_down == entries[-20:]
