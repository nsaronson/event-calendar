import base64
import hashlib
import json
import random
import unittest

from social_calendar.website.auth import SHA256_PREFIX, AuthError, verify


def is_prime(n, rounds=20):
    if n < 4:
        return n in (2, 3)
    d, r = n - 1, 0
    while d % 2 == 0:
        d, r = d // 2, r + 1
    for _ in range(rounds):
        x = pow(random.randrange(2, n - 1), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def prime(bits):
    while True:
        p = random.getrandbits(bits) | (1 << (bits - 1)) | 1
        if is_prime(p):
            return p


def keypair(bits=1024):
    e = 65537
    while True:
        p, q = prime(bits // 2), prime(bits // 2)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, e, pow(e, -1, phi)


def enc(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign(claims, n, d, kid="k1", alg="RS256"):
    head = enc(json.dumps({"alg": alg, "kid": kid}).encode())
    body = enc(json.dumps(claims).encode())
    size = (n.bit_length() + 7) // 8
    digest = SHA256_PREFIX + hashlib.sha256(f"{head}.{body}".encode()).digest()
    padded = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    signature = pow(int.from_bytes(padded, "big"), d, n).to_bytes(size, "big")
    return f"{head}.{body}.{enc(signature)}"


class VerifyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.n, cls.e, cls.d = keypair()
        cls.keys = {"k1": (cls.n, cls.e)}

    def claims(self, **changes):
        base = {"iss": "https://accounts.google.com", "aud": "app", "exp": 2000,
                "email": "Me@Example.com", "email_verified": True}
        return {**base, **changes}

    def check(self, token):
        return verify(token, "app", {"me@example.com"}, now=1000, keys=self.keys)

    def test_accepts_good_token(self):
        self.assertEqual(self.check(sign(self.claims(), self.n, self.d)), "me@example.com")

    def test_rejects(self):
        other_n, _, other_d = keypair()
        bad = {
            "wrong app": sign(self.claims(aud="other"), self.n, self.d),
            "expired": sign(self.claims(exp=100), self.n, self.d),
            "stranger": sign(self.claims(email="x@example.com"), self.n, self.d),
            "unverified": sign(self.claims(email_verified=False), self.n, self.d),
            "not google": sign(self.claims(iss="evil.com"), self.n, self.d),
            "other key": sign(self.claims(), other_n, other_d),
            "unknown kid": sign(self.claims(), self.n, self.d, kid="k2"),
            "alg none": sign(self.claims(), self.n, self.d, alg="none"),
            "garbage": "not.a.token",
        }
        good = sign(self.claims(), self.n, self.d).split(".")
        tampered = enc(json.dumps(self.claims(email="x@example.com")).encode())
        bad["tampered"] = f"{good[0]}.{tampered}.{good[2]}"
        for name, token in bad.items():
            with self.subTest(name), self.assertRaises(AuthError):
                self.check(token)
