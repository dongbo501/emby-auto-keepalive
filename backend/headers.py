import re
from urllib.parse import urlsplit

MASK = "[已脱敏]"
SECRET_PARTS = (
    "password",
    "passwd",
    "pwd",
    "token",
    "apikey",
    "authorization",
    "cookie",
    "session",
    "devicekey",
    "secret",
    "credential",
    "signature",
    "privatekey",
    "accesskey",
    "csrf",
    "xsrf",
    "authentication",
    "bearer",
    "ticket",
)
IDENTITY = {
    "client": "client",
    "clientname": "client",
    "applicationname": "client",
    "appname": "client",
    "clientversion": "version",
    "appversion": "version",
    "applicationversion": "version",
    "device": "device",
    "devicename": "device",
    "deviceid": "device_id",
    "deviceidentifier": "device_id",
    "apiversion": "api",
    "apicompatibility": "api",
}


def normalized(name):
    return re.sub("[^a-z0-9]", "", name.lower())


def sensitive(name):
    name = normalized(name)
    return (
        name in ("key", "auth", "pin", "sid", "proxyauthenticate", "wwwauthenticate")
        or name.endswith(("key", "auth"))
        or "xauth" in name
        or any(word in name for word in SECRET_PARTS)
    )


def secret_value(value):
    return bool(
        re.search(
            r"(?i)\b(?:bearer|basic)\s+\S+|(?:password|passwd|pwd|api[_-]?key|access[_-]?token|device[_-]?key|cookie|secret|token|session|\bkey)\s*[:=]",
            value,
        )
    )


def identity(headers):
    metadata = {}
    for name, value in headers:
        compact = normalized(name)
        if compact in {"authorization", "xembyauthorization", "xmediabrowserauthorization"}:
            for field, val in re.findall(
                r'\b(Client|Version|Device|DeviceId)\s*=\s*"([^"]{1,128})"', value, re.I
            ):
                if not secret_value(val):
                    metadata[
                        {
                            "client": "client",
                            "version": "version",
                            "device": "device",
                            "deviceid": "device_id",
                        }[field.lower()]
                    ] = val
        elif not sensitive(name) and not secret_value(value):
            field = next((v for k, v in IDENTITY.items() if compact.endswith(k)), None)
            if field:
                metadata[field] = value[:128]
    return metadata


def safe_path(path):
    segments = path[:2048].split("/")
    hide_next = False
    for i, segment in enumerate(segments):
        if hide_next or secret_value(segment) or re.search(r"[A-Za-z0-9_=-]{40,}", segment):
            segments[i] = MASK
        hide_next = sensitive(segment) or normalized(segment) in {"login", "auth"}
    return "/".join(segments)


def capture_values(pairs):
    values = {}
    left = 12_000
    for name, value in pairs[:80]:
        name = name.lower()[:128]
        if sensitive(name) or secret_value(value):
            value = MASK
        elif name in {
            "referer",
            "referrer",
            "origin",
            "location",
            "destination",
            "x-original-url",
            "x-rewrite-url",
        }:
            # These fields can contain query credentials or userinfo.
            try:
                url = urlsplit(value)
                value = (url.hostname or "") + safe_path(url.path)
            except ValueError:
                value = MASK
        value = value[: min(768, left)]
        values[name] = value
        left -= len(name) + len(value)
        if left <= 0:
            break
    return values
