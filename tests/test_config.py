import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent.config import load_dotenv

ENV = """
# comment
export A_KEY=one
B_KEY=two # trailing comment
C_KEY="three # not a comment"
EMPTY_KEY=
PRESET_KEY=from-file
"""


class DotEnv(unittest.TestCase):
    def test_parsing_and_precedence(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"PRESET_KEY": "from-env"}, clear=True):
            path = Path(d) / ".env"
            path.write_text(ENV)
            load_dotenv(path)
            self.assertEqual(os.environ["A_KEY"], "one")
            self.assertEqual(os.environ["B_KEY"], "two")
            self.assertEqual(os.environ["C_KEY"], "three # not a comment")
            self.assertNotIn("EMPTY_KEY", os.environ)
            self.assertEqual(os.environ["PRESET_KEY"], "from-env")


if __name__ == "__main__":
    unittest.main()
