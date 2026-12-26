// The setup wizard's HTTPS step: what the API says about DNS providers and certificate jobs, and
// how a job is followed until it ends.
import { api } from "./api/client";

export interface SetupVariable {
  name: string;
  label: string;
  required: boolean;
  set: boolean;
}

export interface SetupProvider {
  id: string;
  label: string;
  where: string;
  variables: SetupVariable[];
  /** Every required variable is set in the container's environment. */
  ready: boolean;
}

export interface SetupOptions {
  providers: SetupProvider[];
  /** The host name the container was told people reach it by, or "". */
  host: string;
  https_port: number;
  /** Whether acme.sh is in this installation. */
  available: boolean;
}

export type StepState = "waiting" | "running" | "done" | "failed";

export interface JobStep {
  id: string;
  label: string;
  state: StepState;
}

export interface CertificateJob {
  id: string;
  kind: "verify" | "issue" | "renew";
  host: string;
  provider: string;
  status: "running" | "succeeded" | "failed";
  percent: number;
  steps: JobStep[];
  log: string[];
  error: string | null;
}

/** How often a running job is asked about. */
export const POLL_MS = 1500;

export function checkCode(setupCode: string): Promise<SetupOptions> {
  return api<SetupOptions>("POST", "/api/setup/check", { setup_code: setupCode });
}

export function startCheck(
  setupCode: string,
  host: string,
  provider: string,
  email: string,
): Promise<CertificateJob> {
  return api<CertificateJob>("POST", "/api/setup/tls/verify", {
    setup_code: setupCode,
    host,
    provider,
    email,
  });
}

export function askCheck(setupCode: string, jobId: string): Promise<CertificateJob> {
  return api<CertificateJob>("POST", "/api/setup/tls/status", {
    setup_code: setupCode,
    job_id: jobId,
  });
}

/** Without an email the administrator's own is used. */
export function startIssue(
  host: string,
  provider: string,
  email?: string,
): Promise<CertificateJob> {
  return api<CertificateJob>("POST", "/api/certificates/issue", { host, provider, email });
}

export function askIssue(jobId: string): Promise<CertificateJob> {
  return api<CertificateJob>("GET", `/api/certificates/jobs/${jobId}`);
}

/** The address people use once the certificate is in place. */
export function secureAddress(host: string, port: number): string {
  const suffix = port === 443 ? "" : `:${String(port)}`;
  return `https://${host}${suffix}`;
}

/** Everything the variables of a provider still lack, in words. */
export function missingVariables(provider: SetupProvider): string[] {
  return provider.variables.filter((v) => v.required && !v.set).map((v) => v.name);
}

/** What the wizard's HTTPS step has chosen. */
export interface HttpsChoice {
  mode: "self-signed" | "letsencrypt";
  host: string;
  provider: string;
  /** The keys were tested successfully for this host and provider. */
  verified: boolean;
}

const LABEL_CHARACTERS = /^[a-z0-9-]+$/;

function isLabel(label: string): boolean {
  return label.length <= 63 && LABEL_CHARACTERS.test(label) && !/^-|-$/.test(label);
}

/** Whether this can be the name a certificate is made for: two or more labels, lower case, not an
 * address. The server checks the same again. */
export function isHostName(host: string): boolean {
  const labels = host.split(".");
  return host.length <= 253 && labels.length >= 2 && labels.every(isLabel) && !/\.\d+$/.test(host);
}

/** A typo check for an address: a name, one @, and a domain with a dot. */
export function looksLikeEmail(value: string): boolean {
  const [name, domain, ...rest] = value.trim().split("@");
  if (name === undefined || name === "" || domain === undefined || rest.length > 0) return false;
  const labels = domain.split(".");
  return (
    labels.length >= 2 &&
    labels.every((label) => label !== "" && !/\s/.test(label)) &&
    !/\s/.test(name)
  );
}
