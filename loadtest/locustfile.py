import os
from locust import HttpUser, between, task


class MarketplaceUser(HttpUser):
    wait_time = between(0.05, 0.2)

    def on_start(self):
        self.token = os.getenv("AUTH_TOKEN", "")
        self.sample_user_id = os.getenv("SAMPLE_USER_ID", "")
        self.headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(4)
    def health_or_landing(self):
        self.client.get("/health")

    @task(3)
    def sitemap_data(self):
        self.client.get("/api/sitemap-data")

    @task(5)
    def open_jobs(self):
        if self.headers:
            self.client.get("/api/jobs/open?includeTotal=false", headers=self.headers)

    @task(3)
    def dashboard(self):
        if self.headers:
            self.client.get("/api/dashboard", headers=self.headers)

    @task(2)
    def profile(self):
        if self.sample_user_id:
            self.client.get(f"/api/profile/{self.sample_user_id}")
