// Run only against an operator-authorized test deployment.
import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 2,
  duration: "15s",
  thresholds: { http_req_duration: ["p(95)<1500"], checks: ["rate==1"] },
};

const base = __ENV.MCP_ORIGIN;
export default function () {
  const response = http.get(base + "/.well-known/oauth-authorization-server");
  check(response, { "metadata is available": r => r.status === 200,
    "PKCE S256 advertised": r => r.status === 200 &&
      r.json("code_challenge_methods_supported").includes("S256") });
  sleep(2);
}
