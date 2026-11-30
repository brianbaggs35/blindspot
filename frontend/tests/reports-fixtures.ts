import type { ReportContent, ReportOut, ReportSummary } from "../src/api/types";

export function summaryOf(changes: Partial<ReportSummary> = {}): ReportSummary {
  return {
    id: "r-1",
    pentest_id: "p-1",
    title: "Autumn pentest report",
    template: "standard",
    updated_at: "2026-11-25T10:00:00Z",
    latest_version: 1,
    ...changes,
  };
}

export function reportOf(changes: Partial<ReportOut> = {}): ReportOut {
  return {
    ...summaryOf(),
    summary: "The storefront held up well, with one configuration gap.",
    created_at: "2026-11-24T09:00:00Z",
    versions: [{ number: 1, generated_at: "2026-11-25T10:00:00Z", generated_by: "Ada Admin" }],
    ...changes,
  };
}

export function contentOf(changes: Partial<ReportContent> = {}): ReportContent {
  return {
    meta: {
      title: "Autumn pentest report",
      template: "standard",
      summary: "The storefront held up well, with one configuration gap.",
      pentest_name: "Acme storefront",
      client: "Acme Ltd",
      box: "black",
      status: "complete",
      number: 1,
      generated_at: "2026-11-25T10:00:00Z",
      generated_by: "Ada Admin",
    },
    scope: {
      in_scope: ["https://shop.example.com"],
      out_of_scope: ["https://shop.example.com/admin"],
      excluded_paths: ["/logout"],
      methods: ["GET", "HEAD"],
    },
    rules: {
      max_risk: "active",
      allow_destructive: false,
      requests_per_second: 5,
      stop_on_first_critical: false,
      notes: "",
    },
    method: {
      methodology_name: "OWASP Web Security Testing Guide",
      methodology_version: 1,
      total: 2,
      counts: { passed: 1, finding: 1 },
      categories: [
        {
          id: "WSTG-INFO",
          name: "Information Gathering",
          tests: [
            {
              test_id: "WSTG-INFO-01",
              name: "Search engine discovery",
              reference: null,
              risk_class: "safe",
              requires: [],
              applies: true,
              status: "passed",
              notes: "",
              evidence: [],
              custom: false,
              touched: true,
            },
          ],
        },
      ],
    },
    findings: [
      {
        number: 1,
        title: "Missing HSTS header",
        severity: "high",
        confidence: "firm",
        status: "new",
        target: "https://shop.example.com",
        category: "Configuration",
        cvss31_score: null,
        cvss4_score: "8.7",
        cwe: ["CWE-319"],
        owasp: "A05",
        description: "The site never asks browsers to stay on HTTPS.",
        remediation: "Send the header.",
        references: ["https://owasp.org/www-project-secure-headers/"],
        cve_ids: [],
        evidence: [
          { kind: "note", title: "How I saw it", body: "No HSTS header seen.", sealed: false },
        ],
      },
    ],
    results: [
      {
        title: "Credential scan",
        tool_id: null,
        status: "ok",
        top_severity: null,
        issue_count: 0,
        ran_at: "2026-11-25T09:00:00Z",
        summary: ["1 credential found (kept sealed)."],
      },
    ],
    ...changes,
  };
}
