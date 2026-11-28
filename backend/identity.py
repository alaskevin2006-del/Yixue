"""Single email syntax, normalization and exact-domain admission policy."""

import re

STUDENT_DOMAIN = "mail2.sysu.edu.cn"
STUDENT_MESSAGE = "仅支持中大学生邮箱（@mail2.sysu.edu.cn）登录"


def normalize_email(value, domains):
    if not isinstance(value, str):
        raise ValueError(STUDENT_MESSAGE)
    address = value.strip().lower()
    if len(address) > 254 or address.count("@") != 1:
        raise ValueError(STUDENT_MESSAGE)
    local, domain = address.split("@")
    if (
        not 1 <= len(local) <= 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
        or domain not in domains
    ):
        raise ValueError(STUDENT_MESSAGE)
    return address
