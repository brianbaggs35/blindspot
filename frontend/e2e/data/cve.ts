// What the CVE screens show, as the API gives it (src/api/types.ts has the types). This file
// imports nothing, so the Playwright specs and the unit tests can both use it.
interface Shown {
  id: string;
  known: boolean;
  stale: boolean;
  notes: string[];
  source: string | null;
  description: string;
  cvss: { score: number; vector: string; version: string; severity: string | null } | null;
  published: string | null;
  modified: string | null;
  cpes: string[];
  fetched_at: string | null;
  kev: {
    vendor: string;
    product: string;
    name: string;
    added: string | null;
    due: string | null;
    ransomware: boolean;
    action: string;
  } | null;
  epss: { score: number; percentile: number; date: string | null } | null;
}

export const log4shell: Shown = {
  id: "CVE-2021-44228",
  known: true,
  stale: false,
  notes: [],
  source: "nvd",
  description: "Apache Log4j2 JNDI features do not protect against attacker controlled LDAP.",
  cvss: {
    score: 10,
    vector: "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H",
    version: "3.1",
    severity: "critical",
  },
  published: "2021-12-10T10:15:09Z",
  modified: "2025-10-21T23:15:00Z",
  cpes: ["cpe:2.3:a:apache:log4j:2.14.1:*:*:*:*:*:*:*"],
  fetched_at: "2026-11-29T12:00:00Z",
  kev: {
    vendor: "Apache",
    product: "Log4j2",
    name: "Apache Log4j2 Remote Code Execution Vulnerability",
    added: "2021-12-10",
    due: "2021-12-24",
    ransomware: true,
    action: "Apply updates per vendor instructions.",
  },
  epss: { score: 0.99999, percentile: 1, date: "2026-11-29" },
};

/** Old data that could not be refreshed: shown, and said to be old. */
export const dated: Shown = {
  ...log4shell,
  id: "CVE-2021-45046",
  stale: true,
  notes: ["The description and CVSS score are from 3 days ago."],
  cvss: { score: 9, vector: "CVSS:3.1/AV:N", version: "3.1", severity: "high" },
  kev: null,
  epss: { score: 0.002, percentile: 0.5, date: "2026-11-26" },
};

/** A CVE no service has described yet. */
export const unknown: Shown = {
  id: "CVE-2026-34480",
  known: false,
  stale: false,
  notes: ["NVD did not answer."],
  source: null,
  description: "",
  cvss: null,
  published: null,
  modified: null,
  cpes: [],
  fetched_at: null,
  kev: null,
  epss: null,
};

/** A CVE with a score that is low and no vector, to show the smaller cases. */
export const slight: Shown = {
  ...log4shell,
  id: "CVE-2020-0001",
  description: "",
  cvss: null,
  kev: null,
  epss: null,
  published: null,
  source: "circl",
  notes: ["The EPSS score is from 2 days ago."],
};

const fresh = {
  checked_at: "2026-11-29T12:00:00Z",
  error: "",
  stale: false,
};

export const status = {
  feeds: [
    {
      ...fresh,
      name: "kev",
      label: "CISA Known Exploited Vulnerabilities",
      refreshed_at: "2026-11-29T12:00:00Z",
      rows: 1500,
    },
    {
      ...fresh,
      name: "epss",
      label: "FIRST EPSS scores",
      refreshed_at: "2026-11-29T12:00:00Z",
      rows: 240000,
    },
  ],
  sources: [
    { name: "NVD", paused: false },
    { name: "CIRCL", paused: false },
    { name: "OSV", paused: false },
    { name: "CISA KEV", paused: false },
    { name: "EPSS", paused: false },
  ],
  nvd_key: false,
  nvd_key_last4: null as string | null,
};

/** The first run: nothing downloaded, a service paused, a key set, and the last download failed. */
export const troubled = {
  feeds: [
    {
      name: "kev",
      label: "CISA Known Exploited Vulnerabilities",
      refreshed_at: null,
      checked_at: "2026-11-29T12:00:00Z",
      rows: 0,
      error: "CISA KEV did not answer",
      stale: true,
    },
    {
      name: "epss",
      label: "FIRST EPSS scores",
      refreshed_at: "2026-11-27T12:00:00Z",
      checked_at: null,
      rows: 240000,
      error: "",
      stale: true,
    },
  ],
  sources: [
    { name: "NVD", paused: true },
    { name: "CIRCL", paused: false },
  ],
  nvd_key: true,
  nvd_key_last4: "5555" as string | null,
};
