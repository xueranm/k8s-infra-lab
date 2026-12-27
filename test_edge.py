import unittest
from edge import render


class EdgeTest(unittest.TestCase):
    region = "us-west-2"
    account = "123456789012"
    arn = "arn:aws:acm:us-west-2:123456789012:certificate/00000000-0000-0000-0000-000000000000"

    def test_internal_only(self):
        output = render(self.arn, "10.22.1.0/24", self.region, self.account)
        self.assertIn("scheme: internal", output)
        self.assertIn("10.22.1.0/24", output)
        self.assertNotIn("CERT_ARN", output)

    def test_reject_broad_or_public(self):
        for network in ["0.0.0.0/0", "10.0.0.0/8", "8.8.8.8/32"]:
            with self.assertRaises(ValueError):
                render(self.arn, network, self.region, self.account)

    def test_reject_wrong_region(self):
        with self.assertRaises(ValueError):
            render(self.arn, "10.0.0.0/24", "us-east-1", self.account)
