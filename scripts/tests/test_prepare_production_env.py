from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "prepare-production-env.py"


class ProductionEnvironmentValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.backend_env = self.root / "backend.env"
        self.frontend_env = self.root / "frontend.env"
        self.frontend_dir = self.root / "frontend"
        self.backend_env.write_text(
            "\n".join(
                [
                    "ENV=prod",
                    "CLIENT_DOMAIN=https://truefit.example.com",
                    "CORS_ORIGINS=https://truefit.example.com",
                    "AUTH_MODE=jwt",
                    "DATABASE_URL=postgresql+asyncpg://user:password@db.example.com:5432/truefit",
                    "REDIS_URL=redis://127.0.0.1:6379/0",
                    "APP_SECRET_KEY=" + "a" * 48,
                    "WEBRTC_TOKEN_SECRET=" + "b" * 48,
                    "GEMINI_API_KEY=live-gemini-key",
                    "FIREBASE_PROJECT_ID=truefit-prod",
                    "STORAGE_PROVIDER=gcs",
                    "GCS_BUCKET=truefit-prod-assets",
                ]
            )
            + "\n"
        )
        self.frontend_env.write_text(
            "\n".join(
                [
                    "VITE_PUBLIC_API_URL=",
                    "VITE_PUBLIC_WS_URL=",
                    "VITE_FIREBASE_API_KEY=public-web-key",
                    "VITE_FIREBASE_AUTH_DOMAIN=truefit-prod.firebaseapp.com",
                    "VITE_FIREBASE_PROJECT_ID=truefit-prod",
                    "VITE_FIREBASE_MESSAGE_SENDER_ID=12345",
                    "VITE_FIREBASE_APP_ID=1:12345:web:abcde",
                    "VITE_FIREBASE_STORAGE_BUCKET=truefit-prod.appspot.com",
                ]
            )
            + "\n"
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                str(self.backend_env),
                str(self.frontend_env),
                str(self.frontend_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_valid_settings_create_frontend_build_env_without_echoing_secrets(self) -> None:
        result = self._run()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("live-gemini-key", result.stdout + result.stderr)
        built_env = (self.frontend_dir / ".env.production.local").read_text()
        self.assertIn("VITE_FIREBASE_PROJECT_ID=truefit-prod", built_env)
        self.assertIn("VITE_PUBLIC_API_URL=\n", built_env)

    def test_template_values_are_rejected(self) -> None:
        self.backend_env.write_text(
            self.backend_env.read_text().replace("live-gemini-key", "CHANGE_ME")
        )

        result = self._run()

        self.assertEqual(result.returncode, 1)
        self.assertIn("GEMINI_API_KEY still has a template value", result.stderr)

    def test_firebase_project_mismatch_is_rejected(self) -> None:
        self.frontend_env.write_text(
            self.frontend_env.read_text().replace(
                "VITE_FIREBASE_PROJECT_ID=truefit-prod", "VITE_FIREBASE_PROJECT_ID=other"
            )
        )

        result = self._run()

        self.assertEqual(result.returncode, 1)
        self.assertIn("must match FIREBASE_PROJECT_ID", result.stderr)


if __name__ == "__main__":
    unittest.main()
