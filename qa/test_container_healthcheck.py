"""Tests for the production container health check."""
import os
import unittest
from unittest.mock import Mock, patch

from scripts.container_healthcheck import main


class ContainerHealthcheckTests(unittest.TestCase):
    def test_healthy_database_readiness_returns_success(self):
        response = Mock()
        response.status = 200
        connection = Mock()
        connection.getresponse.return_value = response
        with patch.dict(os.environ, {"PORT": "8080"}), patch(
            "scripts.container_healthcheck.http.client.HTTPConnection",
            return_value=connection,
        ) as http_connection:
            self.assertEqual(main(), 0)
        http_connection.assert_called_once_with("127.0.0.1", 8080, timeout=3)
        connection.request.assert_called_once_with(
            "GET", "/api/health/ready", headers={"Accept": "application/json"}
        )
        connection.close.assert_called_once()

    def test_unhealthy_status_returns_failure(self):
        response = Mock()
        response.status = 503
        connection = Mock()
        connection.getresponse.return_value = response
        with patch("scripts.container_healthcheck.http.client.HTTPConnection", return_value=connection):
            self.assertEqual(main(), 1)
        connection.close.assert_called_once()

    def test_connection_failure_returns_failure(self):
        connection = Mock()
        connection.request.side_effect = OSError("offline")
        with patch("scripts.container_healthcheck.http.client.HTTPConnection", return_value=connection):
            self.assertEqual(main(), 1)
        connection.close.assert_called_once()

    def test_invalid_port_fails_closed(self):
        with patch.dict(os.environ, {"PORT": "not-a-port"}), patch(
            "scripts.container_healthcheck.http.client.HTTPConnection"
        ) as http_connection:
            self.assertEqual(main(), 1)
        http_connection.assert_not_called()


if __name__ == "__main__":
    unittest.main()
