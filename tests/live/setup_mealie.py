"""Prepare the throwaway Mealie for the live tests and print `export` lines.

Waits for Mealie, seeds English foods and units, creates a non-admin user "claude"
with "can organize", and makes an API token for it.
"""

import os
import sys
import time

import httpx

BASE = os.environ.get("LIVE_MEALIE_URL", "http://localhost:9925")
MCP = os.environ.get("LIVE_MCP_URL", "http://localhost:8001")
CLAUDE_EMAIL, CLAUDE_PASSWORD = "claude@example.test", "claude-live-password-123"


def login(c: httpx.Client, user: str, password: str) -> str:
    r = c.post("/api/auth/token", data={"username": user, "password": password})
    r.raise_for_status()
    return r.json()["access_token"]


def api_token(c: httpx.Client, bearer: str, name: str) -> str:
    r = c.post("/api/users/api-tokens", json={"name": name}, headers={"Authorization": f"Bearer {bearer}"})
    r.raise_for_status()
    return r.json()["token"]


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=30) as c:
        for _ in range(60):
            try:
                if c.get("/api/app/about").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(3)
        else:
            sys.exit("Mealie did not come up")

        admin = login(c, "changeme@example.com", "MyPassword")
        h = {"Authorization": f"Bearer {admin}"}
        if c.get("/api/foods", params={"perPage": 1}, headers=h).json()["total"] == 0:
            for kind in ("foods", "units"):
                c.post(f"/api/groups/seeders/{kind}", json={"locale": "en-US"}, headers=h).raise_for_status()

        me = c.get("/api/users/self", headers=h).json()
        r = c.post("/api/admin/users", headers=h, json={
            "username": "claude", "fullName": "Claude", "email": CLAUDE_EMAIL, "password": CLAUDE_PASSWORD,
            "admin": False, "group": me["group"], "household": me["household"],
            "canOrganize": True, "canManage": False, "canInvite": False, "advanced": False,
        })
        if r.status_code not in (200, 201, 409) and "already" not in r.text.lower():
            r.raise_for_status()
        claude = login(c, CLAUDE_EMAIL, CLAUDE_PASSWORD)

        print(f"export LIVE_MEALIE_URL={BASE}")
        print(f"export LIVE_ADMIN_TOKEN={api_token(c, admin, f'live-admin-{int(time.time())}')}")
        print(f"export LIVE_CLAUDE_TOKEN={api_token(c, claude, f'live-claude-{int(time.time())}')}")
        print(f"export LIVE_MCP_URL={MCP}")
        print("export LIVE_MCP_PASSWORD=live-test-password-0123456789")


if __name__ == "__main__":
    main()
