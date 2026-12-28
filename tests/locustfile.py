# locustfile.py — сценарии для smeta-check
import os
import random
import time
from locust import HttpUser, task, between, tag

DATA_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_PACKAGE = os.path.join(DATA_DIR, "test_package.zip")
API_KEY = "test-key"


class FreeUser(HttpUser):
    """Free: зашёл, создал проект, загрузил пакет, запустил аудит (фоновый)."""
    wait_time = between(5, 15)

    def on_start(self):
        self.headers = {"X-API-Key": API_KEY} if API_KEY else {}
        self.project_id = None

    @tag("light")
    @task(3)
    def list_projects(self):
        self.client.get("/api/projects", headers=self.headers,
                        name="[light] GET /projects")

    @tag("heavy")
    @task
    def upload_and_audit(self):
        with open(TEST_PACKAGE, "rb") as f:
            data = f.read()

        r = self.client.post("/api/projects",
                             json={"name": f"t{random.randint(1, 10**6)}"},
                             headers=self.headers, name="[heavy] POST /projects")
        if r.status_code >= 400:
            return
        try:
            self.project_id = r.json().get("id")
        except ValueError:
            return
        if not self.project_id:
            return

        r = self.client.post(f"/api/projects/{self.project_id}/files",
                             files={"files": ("test_package.zip", data, "application/zip")},
                             headers=self.headers, name="[heavy] POST upload")
        if r.status_code >= 400:
            return

        # Фоновый аудит: мгновенный старт + поллинг статуса
        r = self.client.post(f"/api/projects/{self.project_id}/audit",
                             headers=self.headers, name="[heavy] POST audit (start)")
        if r.status_code >= 400:
            return
        try:
            run_id = r.json().get("run_id")
        except ValueError:
            return
        if not run_id:
            return

        delay = 0.5
        for _ in range(40):                     # потолок ожидания ~60 с
            time.sleep(delay)
            delay = min(delay * 1.5, 3.0)
            r = self.client.get(
                f"/api/projects/{self.project_id}/audit-runs/{run_id}",
                headers=self.headers, name="[heavy] GET audit status")
            if r.status_code >= 400:
                return
            try:
                st = r.json().get("status")
            except ValueError:
                continue
            if st == "done":
                break
            if st == "error":                   # в projects.py статус ошибки — 'error'
                return

    @tag("pagination")
    @task(2)
    def browse_findings(self):
        """Платный сценарий: последний ран -> постраничный протокол."""
        if not self.project_id:
            return
        r = self.client.get(f"/api/projects/{self.project_id}/audit-runs",
                            headers=self.headers,
                            name="[pag] GET audit-runs")
        if r.status_code >= 400:
            return
        try:
            runs = r.json().get("runs", [])
        except ValueError:
            return
        if not runs:
            return
        run_id = runs[0].get("id")
        if not run_id:
            return
        self.client.get(
            f"/api/projects/{self.project_id}/audit-runs/{run_id}/findings",
            params={"offset": 0, "limit": 100},   # эндпоинт принимает offset/limit
            headers=self.headers, name="[pag] GET findings")


# class ApiUser(HttpUser):
#     """Организация: API-клиент гоняет проверки подряд."""
#     wait_time = between(1, 3)
#     weight = 1
#
#     @tag("heavy")
#     @task
#     def api_audit_cycle(self):
#         ...
