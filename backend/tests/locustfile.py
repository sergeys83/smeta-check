import os
from locust import HttpUser, task, between

HERE = os.path.dirname(__file__)
TEST_PACKAGE = os.path.join(HERE, "test_package.zip")
TEST_GGE = os.path.join(HERE, "test_package.gge")

AUDIT_URL = "/api/checks/audit"

MODE = os.environ.get("TEST_MODE", "PACKAGE").upper()


class SmetaUser(HttpUser):
    wait_time = between(2, 8)

    @task(10)
    def audit(self):
        if MODE == "SINGLE":
            path, name, mime = TEST_GGE, "test_package.gge", "application/octet-stream"
            label = "[backend] разовая смета"
        else:
            path, name, mime = TEST_PACKAGE, "test_package.zip", "application/zip"
            label = "[backend] пакет КАЦ"
        with open(path, "rb") as f:
            with self.client.post(
                AUDIT_URL,
                files=[("files", (name, f, mime))],
                catch_response=True,
                name=label,
            ) as resp:
                if resp.status_code == 200:
                    resp.success()
                else:
                    resp.failure(f"HTTP {resp.status_code}: {resp.text[:200]}")

    @task(1)
    def health(self):
        self.client.get("/health", name="[backend] health")
