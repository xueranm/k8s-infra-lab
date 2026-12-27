"""Render an opt-in internal TLS endpoint for one small private IPv4 client network."""
import ipaddress
import os
from pathlib import Path
import re


def render(cert, cidr, region, account):
    match = re.fullmatch(r"arn:aws:acm:([a-z0-9-]+):([0-9]{12}):certificate/([0-9a-fA-F-]{36})", cert)
    if not match or match.groups()[:2] != (region, account):
        raise ValueError("Use an ACM certificate ARN for the selected account and region")
    block = ipaddress.IPv4Network(cidr)
    if block.prefixlen < 24 or not any(
        block.subnet_of(ipaddress.IPv4Network(net))
        for net in ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
    ):
        raise ValueError("Use a private client network /24 or narrower")
    template = Path(__file__).with_name("internal-nlb.yaml.in").read_text()
    return template.replace("CLIENT_CIDR", str(block)).replace("CERT_ARN", cert)


if __name__ == "__main__":
    print(render(*(os.environ[key] for key in ["CERT_ARN", "CLIENT_CIDR", "AWS_REGION", "LAB_ACCOUNT"])))
