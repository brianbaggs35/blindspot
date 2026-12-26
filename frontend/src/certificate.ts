// The certificate page: the certificate Blindspot got from Let's Encrypt, and how it is renewed.
import { api } from "./api/client";
import type { CertificateJob, SetupOptions } from "./setup";

export interface InstalledCertificate {
  host: string;
  provider: string;
  email: string;
  issued_at: string;
  expires_at: string;
  days_left: number;
}

export interface Renewal {
  automatic: boolean;
  days_before: number;
  /** When it renews by itself next; null when it will not. */
  next_at: string | null;
  min_days: number;
  max_days: number;
}

export interface CertificateOverview extends SetupOptions {
  installed: InstalledCertificate | null;
  renewal: Renewal;
  /** A certificate of the owner's is in the certs folder, so that one is served. */
  own_certificate: boolean;
  /** The certificate job started last, if the server still knows one. */
  job: CertificateJob | null;
}

export function getCertificate(): Promise<CertificateOverview> {
  return api<CertificateOverview>("GET", "/api/certificates");
}

export function renewCertificate(): Promise<CertificateJob> {
  return api<CertificateJob>("POST", "/api/certificates/renew");
}

export function saveRenewal(automatic: boolean, daysBefore: number): Promise<Renewal> {
  return api<Renewal>("PUT", "/api/certificates/renewal", {
    automatic,
    days_before: daysBefore,
  });
}
