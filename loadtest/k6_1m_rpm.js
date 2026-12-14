import http from "k6/http";
import ws from "k6/ws";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://localhost";
const WS_URL = (__ENV.WS_URL || BASE_URL.replace(/^http/, "ws")).replace(/\/$/, "");
const TOKEN = __ENV.AUTH_TOKEN || "";
const SAMPLE_JOB_ID = __ENV.SAMPLE_JOB_ID || "";
const SAMPLE_USER_ID = __ENV.SAMPLE_USER_ID || "";

// Target: 1,000,000 requests/minute (~16,667 RPS sustained, 25k RPS peak ramp).
export const options = {
  scenarios: {
    public_reads: {
      executor: "ramping-arrival-rate",
      startRate: 500,
      timeUnit: "1s",
      preAllocatedVUs: 200,
      maxVUs: 2000,
      stages: [
        { target: 4000, duration: "30s" },
        { target: 8500, duration: "1m" },
        { target: 12000, duration: "30s" },
        { target: 0, duration: "15s" },
      ],
      exec: "publicReads",
    },
    api_reads: {
      executor: "ramping-arrival-rate",
      startRate: 500,
      timeUnit: "1s",
      preAllocatedVUs: 200,
      maxVUs: 2000,
      stages: [
        { target: 4000, duration: "30s" },
        { target: 8200, duration: "1m" },
        { target: 13000, duration: "30s" },
        { target: 0, duration: "15s" },
      ],
      exec: "apiReads",
    },
    ws_chat: {
      executor: "constant-vus",
      vus: Number(__ENV.WS_VUS || 100),
      duration: "2m",
      exec: "wsChat",
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<80", "p(99)<150"],
  },
};

export function publicReads() {
  const pick = Math.random();
  if (pick < 0.4) {
    const r = http.get(`${BASE_URL}/`);
    check(r, { "home 200": (res) => res.status === 200 });
  } else if (pick < 0.75) {
    const r = http.get(`${BASE_URL}/api/sitemap-data`);
    check(r, { "sitemap-data 200": (res) => res.status === 200 });
  } else if (SAMPLE_USER_ID) {
    const r = http.get(`${BASE_URL}/api/profile/${SAMPLE_USER_ID}`);
    check(r, { "profile 200": (res) => res.status === 200 });
  } else {
    const r = http.get(`${BASE_URL}/health`);
    check(r, { "health 200": (res) => res.status === 200 });
  }
}

export function apiReads() {
  if (!TOKEN) {
    const r = http.get(`${BASE_URL}/health`);
    check(r, { "health 200": (res) => res.status === 200 });
    return;
  }
  const headers = { Authorization: `Bearer ${TOKEN}` };
  const pick = Math.random();
  if (pick < 0.5) {
    const r = http.get(`${BASE_URL}/api/jobs/open?includeTotal=false`, { headers });
    check(r, { "open jobs 200": (res) => res.status === 200 });
  } else if (pick < 0.8) {
    const r = http.get(`${BASE_URL}/api/dashboard`, { headers });
    check(r, { "dashboard 200": (res) => res.status === 200 });
  } else {
    const r = http.get(`${BASE_URL}/api/auth/session`, { headers });
    check(r, { "session 200": (res) => res.status === 200 });
  }
}

export function wsChat() {
  if (!TOKEN || !SAMPLE_JOB_ID) {
    sleep(1);
    return;
  }
  const tokRes = http.get(`${BASE_URL}/api/room/${SAMPLE_JOB_ID}/socket-token`, {
    headers: { Authorization: `Bearer ${TOKEN}` },
  });
  if (tokRes.status !== 200) {
    sleep(1);
    return;
  }
  const token = tokRes.json("token");
  ws.connect(`${WS_URL}/ws/room/${SAMPLE_JOB_ID}?token=${encodeURIComponent(token)}`, {}, (socket) => {
    socket.on("open", () => {
      socket.send(JSON.stringify({ type: "chatMessage", message: "k6 ping" }));
    });
    socket.setTimeout(() => socket.close(), 3000);
  });
}
