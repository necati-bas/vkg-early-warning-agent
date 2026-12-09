"""AC-T6: nothing the agent reads may name a ground-truth entity or anomaly type."""

import json
import unittest

from agent import prompts, tools
from agent.config import ONTOLOGY_FILE, ROOT


class NoLeakage(unittest.TestCase):
    def test_agent_inputs_do_not_contain_ground_truth(self):
        truth = json.loads((ROOT / "data/csv/anomalies_ground_truth.json").read_text())
        secrets = set()
        for a in truth["anomalies"]:
            secrets |= {a["type"]} | {a[k] for k in ("supplier_id", "batch_id", "station_id") if k in a}
        agent_inputs = {
            "system prompt": prompts.SYSTEM,
            "report task": prompts.DAILY_REPORT_TASK,
            "tool definitions": json.dumps(tools.REPORT_TOOLS),
            "ontology": ONTOLOGY_FILE.read_text(),
        }
        for name, text in agent_inputs.items():
            for secret in secrets:
                with self.subTest(input=name, secret=secret):
                    self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
