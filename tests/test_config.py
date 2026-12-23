import os
import unittest
from unittest.mock import patch

from app.config import Config

BASE = {
    "API_ID": "1234567",
    "API_HASH": "test-hash",
    "BOT_TOKEN": "123456789:test-token",
    "SESSION_STRING": "test-session",
}


def load(**overrides):
    env = {**BASE, **overrides}
    with patch.dict(os.environ, env, clear=True):
        return Config.from_env()


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        cfg = load()
        self.assertEqual(cfg.api_id, 1234567)
        self.assertEqual(cfg.port, 10000)
        self.assertEqual(cfg.max_duration_seconds, 1200)
        self.assertIsNone(cfg.owner_id)
        self.assertIsNone(cfg.spotify_client_id)

    def test_missing_required(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                Config.from_env()

    def test_api_id_must_be_numeric(self):
        with self.assertRaises(RuntimeError):
            load(API_ID="abc")

    def test_owner_and_port_validation(self):
        self.assertEqual(load(OWNER_ID="42", PORT="8080").owner_id, 42)
        with self.assertRaises(RuntimeError):
            load(OWNER_ID="me")
        with self.assertRaises(RuntimeError):
            load(PORT="99999")
        with self.assertRaises(RuntimeError):
            load(MAX_DURATION_SECONDS="0")
        with self.assertRaises(RuntimeError):
            load(PORT="not-a-number")

    def test_spotify_pair_required(self):
        with self.assertRaises(RuntimeError):
            load(SPOTIFY_CLIENT_ID="only-id")
        cfg = load(SPOTIFY_CLIENT_ID="id", SPOTIFY_CLIENT_SECRET="secret")
        self.assertEqual(cfg.spotify_client_id, "id")


if __name__ == "__main__":
    unittest.main()
