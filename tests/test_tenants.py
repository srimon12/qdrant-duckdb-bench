import unittest

from hybrid_lake.tenants import _tenant


class TenantAssignmentTests(unittest.TestCase):
    def test_keyword_rules(self):
        self.assertEqual(_tenant("mortgage rates and refinancing"), "mortgage")
        self.assertEqual(_tenant("how do I file my taxes"), "tax")
        self.assertEqual(_tenant("401k retirement planning"), "retirement")
        self.assertEqual(_tenant("stock portfolio and bonds"), "investing")
        self.assertEqual(_tenant("credit card debt"), "credit")
        self.assertEqual(_tenant("a general question"), "general")

    def test_first_matching_rule_wins(self):
        self.assertEqual(_tenant("mortgage tax deduction"), "mortgage")
        self.assertEqual(_tenant("retirement stock portfolio"), "retirement")


if __name__ == "__main__":
    unittest.main()
