import type { CertificateJob, SetupOptions } from "../src/setup";

export const GOOD = "violet harbour lantern 2026";

export const OPTIONS: SetupOptions = {
  host: "blindspot.example.com",
  https_port: 443,
  available: true,
  providers: [
    {
      id: "ionos",
      label: "IONOS",
      where: "IONOS Developer Console",
      ready: true,
      variables: [
        { name: "IONOS_PREFIX", label: "API key prefix", required: true, set: true },
        { name: "IONOS_SECRET", label: "API key secret", required: true, set: true },
      ],
    },
    {
      id: "cloudflare",
      label: "Cloudflare",
      where: "Cloudflare dashboard",
      ready: false,
      variables: [
        { name: "CF_Token", label: "API token", required: true, set: false },
        { name: "CF_Zone_ID", label: "Zone id", required: false, set: false },
      ],
    },
  ],
};

export function job(
  status: CertificateJob["status"],
  extra: Partial<CertificateJob> = {},
): CertificateJob {
  const done = status === "succeeded";
  return {
    id: "job-1",
    kind: "verify",
    host: "blindspot.example.com",
    provider: "ionos",
    status,
    percent: done ? 100 : 40,
    steps: [
      { id: "keys", label: "Checking the DNS provider's keys", state: "done" },
      { id: "record", label: "Adding the DNS record", state: done ? "done" : "running" },
      {
        id: "wait",
        label: "Waiting for the DNS record to appear",
        state: done ? "done" : "waiting",
      },
    ],
    log: ["Adding TXT value: abc"],
    error: null,
    ...extra,
  };
}
