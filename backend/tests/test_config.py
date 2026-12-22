import os
import subprocess
import sys
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


class DatabasePathTest(unittest.TestCase):
    def test_the_same_database_is_used_from_any_folder(self):
        code = "import sys, dotenv; dotenv.load_dotenv = lambda *a, **k: None; sys.path.insert(0, sys.argv[1]); import config; print(config.settings.database_path)"
        absolute = str(BACKEND.parent / "elsewhere.db")
        for value, expected in (("./travel_agent.db", BACKEND / "travel_agent.db"), (None, BACKEND / "travel_agent.db"), (absolute, absolute)):
            for folder in (BACKEND, BACKEND.parent):
                with self.subTest(value=value, folder=folder):
                    env = {k: v for k, v in os.environ.items() if k != "DATABASE_PATH"} | ({"DATABASE_PATH": value} if value else {})
                    found = subprocess.run([sys.executable, "-c", code, str(BACKEND)], cwd=folder, env=env, capture_output=True, text=True, check=True)
                    self.assertEqual(Path(found.stdout.strip()), Path(expected))


if __name__ == "__main__":
    unittest.main()
