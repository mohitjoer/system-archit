# Load Testing (1,000,000 RPM Target)

## k6 (recommended for 16k+ RPS)
```bash
k6 run \
  -e BASE_URL=https://freelancebase.example.com \
  -e AUTH_TOKEN="<jwt>" \
  -e SAMPLE_JOB_ID="<job-uuid>" \
  -e SAMPLE_USER_ID="<user-uuid>" \
  loadtest/k6_1m_rpm.js
```

## Locust (distributed workers)
```bash
AUTH_TOKEN="<jwt>" SAMPLE_USER_ID="<user-uuid>" \
  locust -f loadtest/locustfile.py --host=http://localhost --headless -u 1000 -r 100 -t 2m
```
