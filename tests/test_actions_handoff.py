"""Keep tunnel failures bounded without retrying rejected identity or approval."""
import io
import urllib.error
from unittest.mock import Mock

import pytest

from ops import actions_handoff


def http_error(status, body):
    return urllib.error.HTTPError("https://coordinator.invalid", status, "error", {}, io.BytesIO(body))


def test_prepare_retries_gateway_html_and_waiting_then_returns_context(monkeypatch):
    post = Mock(side_effect=[
        http_error(502, b"<html>gateway unavailable</html>"),
        http_error(409, b'{"code":"WAITING_FOR_ANALYSIS"}'),
        {"run_id": "canonical-run"},
    ])
    sleep = Mock()
    monkeypatch.setattr(actions_handoff, "post", post)
    monkeypatch.setattr(actions_handoff.time, "sleep", sleep)
    assert actions_handoff.prepare_context({}, "test-token") == {"run_id": "canonical-run"}
    assert post.call_count == 3
    assert sleep.call_count == 2


@pytest.mark.parametrize("status,body,code", [
    (403, b'{"code":"OIDC_VERIFICATION_FAILED"}', "OIDC_VERIFICATION_FAILED"),
    (409, b'{"code":"WORKFLOW_NOT_APPROVED"}', "WORKFLOW_NOT_APPROVED"),
    (401, b"<html>unauthorized</html>", "HTTP_401"),
])
def test_prepare_does_not_retry_rejected_approval_or_identity(monkeypatch, status, body, code):
    post = Mock(side_effect=http_error(status, body))
    monkeypatch.setattr(actions_handoff, "post", post)
    with pytest.raises(RuntimeError, match=code):
        actions_handoff.prepare_context({}, "test-token")
    assert post.call_count == 1


def test_prepare_network_failures_stop_after_bounded_retries(monkeypatch):
    post = Mock(side_effect=urllib.error.URLError("unavailable"))
    monkeypatch.setattr(actions_handoff, "post", post)
    monkeypatch.setattr(actions_handoff.time, "sleep", Mock())
    with pytest.raises(RuntimeError, match="bounded retries"):
        actions_handoff.prepare_context({}, "test-token")
    assert post.call_count == 90


def test_prepare_retries_a_socket_read_timeout(monkeypatch):
    post = Mock(side_effect=[TimeoutError("read timed out"), {"run_id": "canonical-run"}])
    monkeypatch.setattr(actions_handoff, "post", post)
    monkeypatch.setattr(actions_handoff.time, "sleep", Mock())
    assert actions_handoff.prepare_context({}, "test-token") == {"run_id": "canonical-run"}
    assert post.call_count == 2
