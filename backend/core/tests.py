from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.test import TestCase


class StorefrontRouteTests(TestCase):
    def test_staff_portal_uses_react_storefront_for_anonymous_users(self):
        with TemporaryDirectory() as tmpdir:
            template_file = Path(tmpdir) / "react_storefront.html"
            template_file.write_text("<!doctype html><html><body><div id='root'></div></body></html>")

            with mock.patch("core.views.FRONTEND_TEMPLATE_FILE", template_file):
                response = self.client.get("/secure-admin-portal-xyz/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<div id='root'></div>", html=False)

    def test_storefront_page_carries_runtime_supabase_config(self):
        with TemporaryDirectory() as tmpdir:
            template_file = Path(tmpdir) / "react_storefront.html"
            template_file.write_text("<!doctype html><html><head></head><body></body></html>")

            with (
                mock.patch("core.views.FRONTEND_TEMPLATE_FILE", template_file),
                self.settings(
                    STOREFRONT_SUPABASE_PROJECT_ID="demo-project",
                    STOREFRONT_SUPABASE_ANON_KEY="</script><b>",
                ),
            ):
                response = self.client.get("/")

        page = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertIn('window.__SIRDAVID_RUNTIME_CONFIG__={"supabaseProjectId": "demo-project"', page)
        self.assertIn("\\u003C/script\\u003E\\u003Cb\\u003E", page)
        self.assertEqual(page.count("</script>"), 1)
        self.assertLess(page.index("__SIRDAVID_RUNTIME_CONFIG__"), page.index("</head>"))

    def test_storefront_page_has_no_runtime_config_when_unset(self):
        with TemporaryDirectory() as tmpdir:
            template_file = Path(tmpdir) / "react_storefront.html"
            template_file.write_text("<!doctype html><html><head></head><body></body></html>")

            with (
                mock.patch("core.views.FRONTEND_TEMPLATE_FILE", template_file),
                self.settings(STOREFRONT_SUPABASE_PROJECT_ID="", STOREFRONT_SUPABASE_ANON_KEY=""),
            ):
                response = self.client.get("/")

        self.assertNotContains(response, "__SIRDAVID_RUNTIME_CONFIG__")
