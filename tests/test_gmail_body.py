import base64

from resume_tailor_harness.gmail.client import extract_body


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


def _payload_plain(text: str) -> dict:
    return {"mimeType": "text/plain", "body": {"data": _b64(text)}}


def test_extract_body_prefers_text_plain_in_multipart():
    payload = {
        "mimeType": "multipart/alternative",
        "body": {},
        "parts": [
            {"mimeType": "text/html", "body": {"data": _b64("<p>HTML version</p>")}},
            _payload_plain("plain version"),
        ],
    }
    assert extract_body(payload) == "plain version"


def test_extract_body_falls_back_to_html():
    payload = {
        "mimeType": "text/html",
        "body": {"data": _b64("<p>Hello <b>there</b></p>")},
    }
    assert "Hello" in extract_body(payload)
    assert "<p>" not in extract_body(payload)


def test_extract_body_truncates():
    payload = _payload_plain("x" * 10_000)
    assert len(extract_body(payload)) <= 4000


def test_extract_body_accepts_unpadded_base64url():
    payload = _payload_plain("We have decided not to move forward now.")
    assert payload["body"]["data"].endswith("=")
    payload["body"]["data"] = payload["body"]["data"].rstrip("=")
    assert extract_body(payload) == "We have decided not to move forward now."


def test_empty_plain_part_does_not_hide_html_decision():
    payload = {
        "parts": [
            _payload_plain("  \n"),
            {
                "mimeType": "text/html",
                "body": {"data": _b64("<p>We have decided not to move forward.</p>")},
            },
        ]
    }
    assert "decided not to move forward" in extract_body(payload)


def test_text_attachment_is_not_the_message_body():
    attachment = _payload_plain("Unfortunately this is old correspondence")
    attachment["filename"] = "old-message.txt"
    payload = {
        "parts": [attachment, _payload_plain("We are pleased to offer you the role.")]
    }
    assert extract_body(payload) == "We are pleased to offer you the role."


def test_html_quoted_history_is_not_current_evidence():
    html = "<p>We are still reviewing your application.</p><blockquote>We are pleased to offer you the role.</blockquote>"
    assert (
        extract_body({"mimeType": "text/html", "body": {"data": _b64(html)}})
        == "We are still reviewing your application."
    )
