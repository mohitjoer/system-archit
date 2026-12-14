"""Job, proposal, dashboard, sitemap, and notification tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def _register(client: TestClient, *, email: str, password: str, name: str, role: str) -> dict:
    resp = client.post("/api/auth/sign-up", json={"name": name, "email": email, "password": password})
    if resp.status_code == 409:
        resp = client.post("/api/auth/sign-in", json={"email": email, "password": password})
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    reg = {
        "firstName": name.split()[0],
        "lastName": "Test",
        "role": role,
        "bio": f"{role} bio",
    }
    if role == "freelancer":
        reg.update({"skills": ["python"], "experienceLevel": "intermediate", "portfolio": []})
    else:
        reg.update({"companyName": "TestCo", "companyWebsite": "https://test.co"})
    r = client.post("/api/user/register", json=reg)
    assert r.status_code == 200, r.text
    return data


def _new_client(test_db) -> TestClient:
    # test_db fixture is used for its side effects (db setup / monkeypatch)
    c = TestClient(app)
    c.__enter__()
    return c


def test_job_create_list_filter_sort_and_dashboard_sitemap(auth_context):
    client_client, client_info = auth_context(
        email="owner@example.com", password="pass1234", name="Olivia Owner", role="client"
    )
    # Second client to ensure other people's jobs also show up
    other_client, _ = auth_context(
        email="other@example.com", password="pass1234", name="Oscar Other", role="client"
    )

    # Create a few jobs
    j1 = client_client.post(
        "/api/job/create",
        json={
            "title": "Build a React dashboard",
            "description": "Frontend work with charts",
            "category": "Web Development",
            "budget": 500,
            "budgetType": "fixed",
            "deadline": "2030-06-01T00:00:00Z",
        },
    )
    assert j1.status_code == 200
    job1 = j1.json()["data"]
    assert job1["status"] == "open"
    assert job1["budgetType"] == "fixed"

    j2 = client_client.post(
        "/api/job/create",
        json={
            "title": "Logo design",
            "description": "Need a clean logo",
            "category": "Design",
            "budget": 25,
            "budgetMax": 40,
            "budgetType": "hourly",
            "deadline": "2030-05-01T00:00:00Z",
        },
    )
    assert j2.status_code == 200
    job2 = j2.json()["data"]
    assert job2["budgetType"] == "hourly"
    assert job2["budgetMax"] == 40

    j3 = other_client.post(
        "/api/job/create",
        json={
            "title": "Backend API",
            "description": "Build FastAPI service",
            "category": "Web Development",
            "budget": 1500,
            "budgetType": "fixed",
            "deadline": "2030-04-01T00:00:00Z",
        },
    )
    assert j3.status_code == 200
    job3 = j3.json()["data"]

    # List open jobs (default)
    listing = client_client.get("/api/jobs/open")
    assert listing.status_code == 200
    body = listing.json()
    assert body["success"] is True
    assert body["total"] >= 3
    titles = [j["title"] for j in body["data"]]
    assert "Build a React dashboard" in titles
    assert "Logo design" in titles
    assert "Backend API" in titles

    # Search filter
    search = client_client.get("/api/jobs/open", params={"search": "react"})
    assert search.status_code == 200
    s_titles = [j["title"] for j in search.json()["data"]]
    assert "Build a React dashboard" in s_titles
    assert "Logo design" not in s_titles

    # Category substring filter ("design" should match "Design")
    cat = client_client.get("/api/jobs/open", params={"category": "design"})
    assert cat.status_code == 200
    cat_titles = [j["title"] for j in cat.json()["data"]]
    assert "Logo design" in cat_titles
    assert "Build a React dashboard" not in cat_titles

    # Hourly budgetMax ceiling filter: $25-40/hr should match max=40, but not max=30
    hourly_match = client_client.get(
        "/api/jobs/open",
        params={"budgetType": "hourly", "max": 40},
    )
    assert hourly_match.status_code == 200
    hm_titles = [j["title"] for j in hourly_match.json()["data"]]
    assert "Logo design" in hm_titles

    hourly_no_match = client_client.get(
        "/api/jobs/open",
        params={"budgetType": "hourly", "max": 30},
    )
    assert hourly_no_match.status_code == 200
    hnm_titles = [j["title"] for j in hourly_no_match.json()["data"]]
    assert "Logo design" not in hnm_titles

    # Sort by budget_high
    sorted_resp = client_client.get("/api/jobs/open", params={"sort": "budget_high"})
    assert sorted_resp.status_code == 200
    budgets = [j["budget"] for j in sorted_resp.json()["data"]]
    assert budgets == sorted(budgets, reverse=True)

    # Pagination (page size is 12 in service; just ensure page param works)
    page1 = client_client.get("/api/jobs/open", params={"page": 1})
    assert page1.status_code == 200
    assert page1.json()["page"] == 1
    assert page1.json()["pageSize"] == 12

    # Edit job
    edit = client_client.patch(
        f"/api/job/edit/{job1['jobId']}",
        json={"title": "Build a React dashboard v2", "budget": 600},
    )
    assert edit.status_code == 200
    assert edit.json()["data"]["title"] == "Build a React dashboard v2"
    assert edit.json()["data"]["budget"] == 600

    # Cancel job (must be cancelled by the owner)
    cancel = other_client.patch(f"/api/job/{job3['jobId']}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["data"]["status"] == "cancelled"

    # Cancelled jobs should not show in open listing
    after_cancel = client_client.get("/api/jobs/open")
    after_titles = [j["title"] for j in after_cancel.json()["data"]]
    assert "Backend API" not in after_titles

    # Dashboard for client
    dash = client_client.get("/api/dashboard")
    assert dash.status_code == 200
    dash_body = dash.json()
    assert dash_body["role"] == "client"
    assert dash_body["client"]["userId"] == client_info["user"]["id"]
    assert isinstance(dash_body["jobs"], list)
    assert any(j["jobId"] == job1["jobId"] for j in dash_body["jobs"])

    # Sitemap
    sitemap = client_client.get("/api/sitemap-data")
    assert sitemap.status_code == 200
    sm = sitemap.json()
    assert "jobs" in sm and "freelancers" in sm
    assert any(j["jobId"] == job1["jobId"] for j in sm["jobs"])
    # cancelled job should not be in sitemap open jobs
    assert not any(j["jobId"] == job3["jobId"] for j in sm["jobs"])
    assert isinstance(sm["freelancers"], list)


def test_proposal_lifecycle_accept_notifications_and_completion(auth_context):
    client_client, client_info = auth_context(
        email="client2@example.com", password="pass1234", name="Clara Client", role="client"
    )
    freelancer_a_client, freelancer_a_info = auth_context(
        email="freela@example.com", password="pass1234", name="Al Freelance", role="freelancer"
    )
    freelancer_b_client, freelancer_b_info = auth_context(
        email="freelb@example.com", password="pass1234", name="Bea Freelance", role="freelancer"
    )

    # Client creates a job
    job_resp = client_client.post(
        "/api/job/create",
        json={
            "title": "Mobile app",
            "description": "Build a mobile app",
            "category": "Mobile",
            "budget": 1000,
            "budgetType": "fixed",
            "deadline": "2030-07-01T00:00:00Z",
        },
    )
    assert job_resp.status_code == 200
    job_id = job_resp.json()["data"]["jobId"]

    # Freelancer A submits proposal
    p1 = freelancer_a_client.post(
        "/api/proposal",
        json={
            "jobId": job_id,
            "message": "I can do this well",
            "proposedAmount": 900,
            "estimatedDays": 14,
        },
    )
    assert p1.status_code == 200
    p1_body = p1.json()
    assert p1_body["success"] is True
    proposal_a_id = p1_body["data"]["proposalId"]
    assert p1_body["data"]["status"] == "pending"

    # Duplicate proposal from A -> 409
    dup = freelancer_a_client.post(
        "/api/proposal",
        json={
            "jobId": job_id,
            "message": "Another try",
            "proposedAmount": 800,
            "estimatedDays": 10,
        },
    )
    assert dup.status_code == 409

    # Freelancer B submits proposal
    p2 = freelancer_b_client.post(
        "/api/proposal",
        json={
            "jobId": job_id,
            "message": "I can do it cheaper",
            "proposedAmount": 850,
            "estimatedDays": 12,
        },
    )
    assert p2.status_code == 200
    proposal_b_id = p2.json()["data"]["proposalId"]

    # Client lists proposals for job
    listing = client_client.get(f"/api/proposals/{job_id}")
    assert listing.status_code == 200
    proposals = listing.json()["data"]
    assert len(proposals) == 2
    ids = {p["proposalId"] for p in proposals}
    assert ids == {proposal_a_id, proposal_b_id}
    # Enriched freelancer info
    a_entry = next(p for p in proposals if p["proposalId"] == proposal_a_id)
    assert a_entry["freelancerId"]["userId"] == freelancer_a_info["user"]["id"]
    assert a_entry["freelancerId"]["name"]

    # Client notifications should include proposal_received
    client_notifs = client_client.get("/api/notifications")
    assert client_notifs.status_code == 200
    cn = client_notifs.json()
    assert cn["success"] is True
    assert cn["unreadCount"] >= 2
    types = [n["type"] for n in cn["data"]]
    assert "proposal_received" in types

    # Mark one notification as read
    first_notif_id = cn["data"][0]["notificationId"]
    mark_one = client_client.patch(
        "/api/notifications",
        json={"action": "markRead", "notificationId": first_notif_id},
    )
    assert mark_one.status_code == 200
    after_one = client_client.get("/api/notifications")
    # unreadCount should have decreased by 1
    assert after_one.json()["unreadCount"] == cn["unreadCount"] - 1

    # Mark all read
    mark_all = client_client.patch("/api/notifications", json={"action": "markAllRead"})
    assert mark_all.status_code == 200
    after_all = client_client.get("/api/notifications")
    assert after_all.json()["unreadCount"] == 0

    # Accept freelancer A's proposal
    accept = client_client.patch(f"/api/action-proposal/{proposal_a_id}/accept?jobId={job_id}")
    assert accept.status_code == 200
    assert "accepted" in accept.json()["message"].lower()

    # Job should now be in-progress, assigned to A, budget updated to proposed amount
    job_detail = client_client.get(f"/api/job/{job_id}")
    assert job_detail.status_code == 200
    job = job_detail.json()["data"]
    assert job["status"] == "in-progress"
    assert job["freelancerId"] == freelancer_a_info["user"]["id"]
    assert job["acceptedProposalId"] == proposal_a_id
    assert job["budget"] == 900

    # Proposals: A accepted, B rejected
    listing2 = client_client.get(f"/api/proposals/{job_id}")
    pmap = {p["proposalId"]: p["status"] for p in listing2.json()["data"]}
    assert pmap[proposal_a_id] == "accepted"
    assert pmap[proposal_b_id] == "rejected"

    # Freelancer A got acceptance notification, B got rejection notification
    a_notifs = freelancer_a_client.get("/api/notifications")
    a_types = [n["type"] for n in a_notifs.json()["data"]]
    assert "proposal_accepted" in a_types

    b_notifs = freelancer_b_client.get("/api/notifications")
    b_types = [n["type"] for n in b_notifs.json()["data"]]
    assert "proposal_rejected" in b_types

    # Both sides confirm completion
    c_confirm = client_client.put(
        f"/api/job/{job_id}/confirm-completion",
        json={"role": "client"},
    )
    assert c_confirm.status_code == 200
    assert c_confirm.json()["job"]["clientMarkedComplete"] is True
    assert c_confirm.json()["job"]["status"] == "in-progress"  # not done yet

    f_confirm = freelancer_a_client.put(
        f"/api/job/{job_id}/confirm-completion",
        json={"role": "freelancer"},
    )
    assert f_confirm.status_code == 200
    final_job = f_confirm.json()["job"]
    assert final_job["freelancerMarkedComplete"] is True
    assert final_job["status"] == "completed"
    assert final_job["finishedAt"] is not None

    # Accepted proposal marked completed
    listing3 = client_client.get(f"/api/proposals/{job_id}")
    pmap3 = {p["proposalId"]: p["status"] for p in listing3.json()["data"]}
    assert pmap3[proposal_a_id] == "completed"

    # Freelancer dashboard reflects jobsFinished contains the job
    f_dash = freelancer_a_client.get("/api/dashboard")
    assert f_dash.status_code == 200
    f_body = f_dash.json()
    assert f_body["role"] == "freelancer"
    assert job_id in f_body["freelancer"]["jobsFinished"]
    assert job_id not in f_body["freelancer"]["jobsInProgress"]

    # Client dashboard also shows job completed
    c_dash = client_client.get("/api/dashboard")
    c_jobs = {j["jobId"]: j for j in c_dash.json()["jobs"]}
    assert c_jobs[job_id]["status"] == "completed"
