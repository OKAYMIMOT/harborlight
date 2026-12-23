"""Verify response security headers are applied to normal and early-return responses."""
import unittest
from fastapi.testclient import TestClient
import main

class SecurityHeadersTests(unittest.TestCase):
    def setUp(self):
        self.previous=main.APP_ENV
        self.previous_auth_disabled=main.AUTH_DISABLED
        main.APP_ENV="production"
        main.AUTH_DISABLED=False
        self.client=TestClient(main.app,base_url="https://harborlight.test")

    def tearDown(self):
        main.APP_ENV=self.previous
        main.AUTH_DISABLED=self.previous_auth_disabled

    def assert_security_headers(self,response):
        self.assertEqual(response.headers.get("x-content-type-options"),"nosniff")
        self.assertIn(response.headers.get("x-frame-options"),("DENY","SAMEORIGIN"))
        self.assertEqual(response.headers.get("x-permitted-cross-domain-policies"),"none")
        self.assertEqual(response.headers.get("cross-origin-opener-policy"),"same-origin")
        self.assertEqual(response.headers.get("cross-origin-resource-policy"),"same-origin")
        csp=response.headers.get("content-security-policy","")
        self.assertTrue("frame-ancestors 'none'" in csp or "frame-ancestors 'self'" in csp)
        self.assertEqual(response.headers.get("strict-transport-security"),"max-age=31536000")

    def test_headers_on_unauthenticated_early_return(self):
        response=self.client.get("/api/requests")
        self.assertEqual(response.status_code,401)
        self.assert_security_headers(response)
        self.assertEqual(response.headers.get("cache-control"),"no-store")
        self.assertEqual(response.headers.get("pragma"),"no-cache")

    def test_headers_on_public_health_and_static_page(self):
        for response in (self.client.get("/api/health"),self.client.get("/")):
            self.assert_security_headers(response)

    def test_hsts_is_not_added_in_development(self):
        main.APP_ENV="development"
        response=self.client.get("/api/health")
        self.assertNotIn("strict-transport-security",response.headers)

if __name__=="__main__":
    unittest.main(verbosity=2)
