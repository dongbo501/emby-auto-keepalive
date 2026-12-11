from urllib.request import urlopen

if __name__ == "__main__":
    for url in (
        "http://127.0.0.1:18080/healthz",
        "http://127.0.0.1:18096/.well-known/keepalive-health",
    ):
        with urlopen(url, timeout=2) as response:
            assert response.status == 200
