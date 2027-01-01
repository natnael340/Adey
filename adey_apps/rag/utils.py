import re


def visitor_session_id(query, cookies) -> str:
    """Browsers block our cookie on customer sites, so the widget keeps its session id itself and sends it."""
    session_id = query.get("session_id", "")
    if re.fullmatch(r"[0-9a-f]{32}", session_id):
        return session_id
    return cookies.get("user_session_id", "")


def key_value_to_dict(value) -> dict:
    return dict(
        item.strip().split("=") for item in value.split(";")
    )


def clean_text(text: str) -> str:
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r" +$", "", text, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text)
