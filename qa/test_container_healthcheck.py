"""Tests for the production container health check."""
import os
import unittest
from unittest.mock import Mock, patch

from scripts.container_healthcheck import main


class ContainerHealthcheckTests(unittest.TestCase):
    def test_healthy_database_readiness_returns_success(self):
        response = Mock()
        response.status = 200
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch.dict(os.environ, {"PORT": "8080"}), patch(
            "scripts.container_healthcheck.urllib.request.urlopen", return_value=response
        ) as urlopen:
            self.assertEqual(main(), 0)
        self.assertEqual(urlopen.call_args.args[0].full_url, "http://127.0.0.1:8080/api/health/ready")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 3)

    def test_unhealthy_status_returns_failure(self):
        response = Mock()
        response.status = 503
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch("scripts.container_healthcheck.urllib.request.urlopen", return_value=response):
            self.assertEqual(main(), 1)

    def test_connection_failure_returns_failure(self):
        with patch("scripts.container_healthcheck.urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertEqual(main(), 1)

    def test_invalid_port_fails_closed(self):
        with patch.dict(os.environ, {"PORT": "not-a-port"}), patch(
            "scripts.container_healthcheck.urllib.request.urlopen"
        ) as urlopen:
            self.assertEqual(main(), 1)
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
