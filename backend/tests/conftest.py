import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")


@pytest.fixture(scope="session", autouse=True)
def _inject_app_login_token():
    user, pwd = os.environ.get("APP_LOGIN_USER"), os.environ.get("APP_LOGIN_PASSWORD")
    if not user or not pwd or not BASE_URL:
        yield
        return
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"username": user, "password": pwd}, timeout=30)
    if r.status_code != 200:
        yield
        return
    token = r.json()["token"]
    orig_request = requests.Session.request

    def patched(self, method, url, *args, **kwargs):
        headers = kwargs.pop("headers", None) or {}
        headers.setdefault("Authorization", f"Bearer {token}")
        kwargs["headers"] = headers
        return orig_request(self, method, url, *args, **kwargs)

    requests.Session.request = patched
    yield
    requests.Session.request = orig_request
    requests.post(f"{BASE_URL}/api/auth/logout", headers={"Authorization": f"Bearer {token}"}, timeout=30)
