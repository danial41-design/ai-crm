import http from "k6/http";
import { check, fail, sleep } from "k6";

// Two scenarios on purpose: probes prove the process and its dependencies answer,
// while the authenticated journey exercises the tenant-scoped read path that real
// traffic actually uses. Health checks alone would pass even with a broken CRM.
// Note: tuning vars deliberately avoid the reserved K6_ prefix. K6_VUS/K6_DURATION
// are consumed by k6 itself and would discard the scenarios below.
export const options = {
  scenarios: {
    probes: {
      executor: "constant-vus",
      exec: "probes",
      vus: Number(__ENV.LOAD_VUS || 10),
      duration: __ENV.LOAD_DURATION || "30s",
    },
    authenticated: {
      executor: "constant-vus",
      exec: "authenticatedReads",
      vus: Number(__ENV.LOAD_AUTH_VUS || 5),
      duration: __ENV.LOAD_DURATION || "30s",
      startTime: "2s",
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<500"],
    "http_req_duration{endpoint:leads}": ["p(95)<800"],
    checks: ["rate>0.99"],
  },
};

const BASE_URL = __ENV.API_URL || "http://localhost:8000";
const API = `${BASE_URL}${__ENV.API_PREFIX || "/api/v1"}`;
const JSON_HEADERS = { "Content-Type": "application/json" };

export function setup() {
  // One organization is registered up front; the load VUs reuse its token so the
  // measurement reflects read throughput rather than repeated account creation.
  const suffix = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`;
  const payload = {
    email: `k6-${suffix}@acme-crm.example`,
    password: "k6-load-test-password",
    full_name: "K6 Load Owner",
    organization_name: `K6 Load ${suffix}`,
    country: "KZ",
    city: "Almaty",
    timezone: "Asia/Almaty",
    currency: "KZT",
    business_type: "load-test",
  };
  const response = http.post(`${API}/auth/register`, JSON.stringify(payload), {
    headers: JSON_HEADERS,
    tags: { endpoint: "register" },
  });
  if (response.status !== 201) {
    fail(`registration failed with ${response.status}: ${response.body}`);
  }
  return { token: response.json("access_token") };
}

export function probes() {
  const health = http.get(`${BASE_URL}/health`, { tags: { endpoint: "health" } });
  const ready = http.get(`${BASE_URL}/ready`, { tags: { endpoint: "ready" } });
  const metrics = http.get(`${BASE_URL}/metrics`, { tags: { endpoint: "metrics" } });
  check(health, { "health is 200": (response) => response.status === 200 });
  check(ready, {
    "ready is 200": (response) => response.status === 200,
    "dependencies are ready": (response) => {
      const body = response.json();
      return body.postgres === "ok" && body.redis === "ok";
    },
  });
  check(metrics, {
    "metrics is 200": (response) => response.status === 200,
    "metrics expose pipeline gauges": (response) =>
      response.body.includes("crm_outbox_backlog_seconds"),
  });
  sleep(1);
}

export function authenticatedReads(data) {
  const auth = {
    headers: { ...JSON_HEADERS, Authorization: `Bearer ${data.token}` },
  };
  const me = http.get(`${API}/auth/me`, { ...auth, tags: { endpoint: "me" } });
  const leads = http.get(`${API}/leads`, { ...auth, tags: { endpoint: "leads" } });
  const pipelines = http.get(`${API}/pipelines`, {
    ...auth,
    tags: { endpoint: "pipelines" },
  });

  check(me, {
    "me is 200": (response) => response.status === 200,
    "me is tenant scoped": (response) => Boolean(response.json("organization_id")),
  });
  check(leads, {
    "leads is 200": (response) => response.status === 200,
    "leads returns a list": (response) => Array.isArray(response.json()),
  });
  check(pipelines, { "pipelines is 200": (response) => response.status === 200 });

  // An unauthenticated read of the same resource must still be refused under load.
  // 401 is the expected outcome here, so it must not count towards http_req_failed.
  const anonymous = http.get(`${API}/leads`, {
    tags: { endpoint: "leads_anon" },
    responseCallback: http.expectedStatuses(401),
  });
  check(anonymous, {
    "anonymous read is refused": (response) => response.status === 401,
  });
  sleep(1);
}
