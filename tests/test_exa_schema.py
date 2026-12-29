import importlib.util
import unittest
from pathlib import Path


class ContractDiff(unittest.TestCase):
    def test_detects_new_fields_and_changed_limits_but_ignores_example_churn(self):
        path = Path(__file__).resolve().parents[1] / "scripts/check_exa_schema.py"
        self.assertTrue(path.is_file())
        spec = importlib.util.spec_from_file_location("exa_schema", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        data = {"type":"number", "maximum":100, "example":5}
        schema = {"components":{"schemas":{"AgentBudget":{"properties":{"maxCostDollars":data}}}},
                  "paths":{"/agent/runs":{"post":{"parameters":[]}}}}
        original = mod.contract(schema)
        data["example"] = 10
        self.assertEqual(original, mod.contract(schema))
        data["maximum"] = 99
        self.assertNotEqual(original, mod.contract(schema))
        data["maximum"] = 100
        schema["components"]["schemas"]["AgentBudget"]["properties"]["newLimit"] = {"type":"integer"}
        self.assertNotEqual(original, mod.contract(schema))
        before = mod.contract(schema)
        schema["paths"]["/agent/runs"]["post"]["parameters"].append({"name":"Exa-Beta","required":True})
        self.assertNotEqual(before, mod.contract(schema))
