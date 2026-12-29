"""Synthetic keys only. Never read the user's real environment or home directory."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import brave
import exa

PROVIDERS = [(exa, "EXA_API_KEY", exa.ExaAuthError),
             (brave, "BRAVE_SEARCH_API_KEY", brave.BraveError)]


class ProviderCredentials(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, {"HOME": tmp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_removed_environment_key_is_not_reused(self):
        for client, name, error in PROVIDERS:
            with self.subTest(provider=name):
                os.environ[name] = "fixture-token"
                self.assertEqual(client._get_api_key(), "fixture-token")
                del os.environ[name]
                with self.assertRaises(error):
                    client._get_api_key()

    def test_file_key_rotation_and_sign_out(self):
        keys = self.home / ".prime/agent/keys"
        keys.mkdir(parents=True)
        for client, name, error in PROVIDERS:
            with self.subTest(provider=name):
                path = keys / (client.__name__ + ".key")
                path.write_text("first-fake-value\n")
                self.assertEqual(client._get_api_key(), "first-fake-value")
                path.write_text("second-fake-value\n")
                self.assertEqual(client._get_api_key(), "second-fake-value")
                path.unlink()
                with self.assertRaises(error):
                    client._get_api_key()

    def test_shared_dotenv_requires_the_right_assignment(self):
        path = self.home / ".env"
        for client, name, _ in PROVIDERS:
            with self.subTest(provider=name):
                path.write_text("unrelated-bare-value\nexport " + name + "='synthetic-key'\n")
                self.assertEqual(client._get_api_key(), "synthetic-key")
                self.assertNotIn(name, os.environ)

    def test_unresolved_variables_and_unrelated_entries_are_ignored(self):
        for client, name, error in PROVIDERS:
            for v in ("$"+name, "$"+"{"+name+"}", "  "):
                with self.subTest(provider=name, placeholder=v):
                    os.environ[name] = v
                    (self.home / ".env").write_text(name + "=" + v + "\nOTHER=unrelated\n")
                    with self.assertRaises(error):
                        client._get_api_key()

    def test_brave_uses_the_same_priority_as_its_mcp_server(self):
        os.environ.update(BRAVE_API_KEY="secondary", BRAVE_SEARCH_API_KEY="preferred")
        self.assertEqual(brave._get_api_key(), "preferred")
        del os.environ["BRAVE_SEARCH_API_KEY"]
        self.assertEqual(brave._get_api_key(), "secondary")
