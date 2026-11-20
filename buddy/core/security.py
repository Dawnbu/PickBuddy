import hashlib

from argon2 import PasswordHasher

hasher = PasswordHasher()


def digest(value):
    return hashlib.sha256(value.encode()).digest()
