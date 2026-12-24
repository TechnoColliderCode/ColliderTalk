"""Identity of one observed TeamTalk connection, never an account name."""


def same_participant(expected, current):
    return bool(expected and current and expected.get("connection_id") and
                expected.get("user_id") == current.get("user_id") and
                expected["connection_id"] == current.get("connection_id"))


def display_name(user):
    name = user.get("nickname") or user.get("username") or "User"
    return f"{name} (client {user['user_id']})" if user.get("user_id") else name
