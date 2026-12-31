"""Verify automatic publication when the worker has no replay job."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from apps.worker.main import main


def test_daemon_publishes_without_requiring_manual_api_call():
    session = MagicMock()
    factory = MagicMock()
    factory.return_value.__enter__.return_value = session
    github = SimpleNamespace(is_configured=True)
    with (
        patch("apps.worker.main.create_db_engine"),
        patch("apps.worker.main.create_session_factory", return_value=factory),
        patch("apps.worker.main.build_artifact_store"),
        patch("apps.worker.main.build_model_adapter"),
        patch("apps.worker.main.GitHubAppClient", return_value=github),
        patch("apps.worker.main.process_one_job", side_effect=[False, KeyboardInterrupt]),
        patch("apps.worker.main.publish_pending_outbox") as publish,
        patch("apps.worker.main.time.sleep"),
    ):
        main()
    publish.assert_called_once_with(session, github)


def test_daemon_does_not_publish_without_app_configuration():
    with (
        patch("apps.worker.main.create_db_engine"),
        patch("apps.worker.main.create_session_factory"),
        patch("apps.worker.main.build_artifact_store"),
        patch("apps.worker.main.build_model_adapter"),
        patch("apps.worker.main.GitHubAppClient", return_value=SimpleNamespace(is_configured=False)),
        patch("apps.worker.main.process_one_job", side_effect=[False, KeyboardInterrupt]),
        patch("apps.worker.main.publish_pending_outbox") as publish,
        patch("apps.worker.main.time.sleep"),
    ):
        main()
    publish.assert_not_called()
