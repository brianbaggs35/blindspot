// What the audit trail's action codes mean, in words. The API is the authority on the codes
// (each `audit.record` call, checked by backend/tests/test_audit_detail.py); a code this list does
// not know is shown as it is.
import type { AuditEvent } from "./api/types";

export const AUDIT_ACTIONS: ReadonlyMap<string, string> = new Map(
  Object.entries({
    "auth.setup": "First administrator created",
    "auth.login": "Signed in with a password",
    "auth.logout": "Signed out",
    "auth.password": "Changed own password",
    "auth.reauthenticate": "Confirmed password",
    "auth.lockout": "Account locked after failed sign-ins",
    "auth.session_end": "Ended a session",
    "passkey.add": "Added a passkey",
    "passkey.rename": "Renamed a passkey",
    "passkey.remove": "Removed a passkey",
    "passkey.login": "Signed in with a passkey",
    "passkey.clone_suspected": "Passkey may have been copied",
    "user.create": "Added an account",
    "user.update": "Changed an account",
    "user.password_reset": "Reset an account's password",
    "user.sign_out": "Signed an account out everywhere",
    "user.delete": "Deleted an account",
    "agent.config.refused": "Refused an agent's settings",
    "agent.config.rollback": "Went back to earlier agent settings",
    "agent.config.save": "Saved an agent's settings",
    "agents.budget": "Changed the agents' limits",
    "agents.prompt_activate": "Chose an agent prompt",
    "agents.prompt_add": "Added an agent prompt",
    "agents.techniques": "Changed the agents' techniques",
    "ai.role_default": "Chose the model for a role",
    "certificate.issue": "Issued a certificate",
    "certificate.renew": "Renewed the certificate",
    "certificate.renewal": "Changed certificate renewal",
    "cve.refresh": "Refreshed the CVE data",
    "cve.settings": "Changed the CVE settings",
    "finding.bulk_delete": "Deleted several findings",
    "finding.bulk_restore": "Restored several findings",
    "finding.bulk_set_status": "Set the status of several findings",
    "finding.create": "Added a finding",
    "finding.cves": "Changed a finding's CVEs",
    "finding.delete": "Deleted a finding",
    "finding.export": "Exported findings",
    "finding.import": "Imported findings",
    "finding.promote": "Made findings from a result",
    "finding.restore": "Restored a finding",
    "finding.status": "Changed a finding's status",
    "finding.update": "Changed a finding",
    "methodology.disable": "Turned a methodology off",
    "methodology.enable": "Turned a methodology on",
    "methodology.order.change": "Changed the execution order",
    "methodology.order.reset": "Put back the checklist's order",
    "methodology.playbook.change": "Changed a test's playbook",
    "methodology.playbook.reset": "Put a test's playbook back",
    "methodology.reload": "Read the packs folder",
    "methodology.update": "Updated a methodology",
    "mission.approve": "Approved an agent's step",
    "mission.cancel": "Stopped the agents",
    "mission.deny": "Denied an agent's step",
    "mission.pause": "Paused the agents",
    "mission.resume": "Resumed the agents",
    "mission.review_approve": "Approved a category's results",
    "mission.start": "Deployed agents",
    "pentest.account.add": "Added a test account to a pentest",
    "pentest.account.change": "Changed a pentest's test account",
    "pentest.account.remove": "Removed a pentest's test account",
    "pentest.archive": "Archived a pentest",
    "pentest.attest": "Confirmed authorization",
    "pentest.attestation.withdraw": "Withdrew authorization",
    "pentest.check": "Updated the checklist",
    "pentest.check.custom_add": "Added a custom test",
    "pentest.check.custom_remove": "Removed a custom test",
    "pentest.check.reset": "Reset a checklist entry",
    "pentest.clone": "Copied a pentest",
    "pentest.create": "Created a pentest",
    "pentest.delete": "Moved a pentest to the trash",
    "pentest.export": "Exported a pentest",
    "pentest.import": "Imported a pentest",
    "pentest.letter.remove": "Removed an authorization letter",
    "pentest.letter.upload": "Uploaded an authorization letter",
    "pentest.purge": "Deleted a pentest for good",
    "pentest.restore": "Restored a pentest",
    "pentest.source.ai_consent": "Changed whether source code may go to AI",
    "pentest.source.import": "Imported source code",
    "pentest.source.remove": "Removed source code",
    "pentest.status": "Changed a pentest's status",
    "pentest.unarchive": "Unarchived a pentest",
    "pentest.update": "Changed a pentest",
    "provider.create": "Added an AI provider",
    "provider.delete": "Removed an AI provider",
    "provider.model_add": "Added a model",
    "provider.model_remove": "Removed a model",
    "provider.model_update": "Changed a model",
    "provider.test": "Tested an AI provider",
    "provider.update": "Changed an AI provider",
    "report.create": "Created a report",
    "report.delete": "Deleted a report",
    "report.export": "Exported a report",
    "report.generate": "Generated a report",
    "report.update": "Changed a report",
    "result.bulk_delete": "Deleted several results",
    "result.bulk_restore": "Restored several results",
    "result.bulk_tag": "Tagged several results",
    "result.bulk_untag": "Untagged several results",
    "result.create": "Added a result",
    "result.delete": "Deleted a result",
    "result.import": "Imported a result",
    "result.restore": "Restored a result",
    "result.reveal": "Revealed a secret in a result",
    "result.update": "Changed a result",
    "terms.accept": "Accepted the terms",
    "tool.custom.create": "Added a custom tool",
    "tool.custom.delete": "Removed a custom tool",
    "tool.custom.update": "Changed a custom tool",
    "tool.policy.grant": "Gave agents a tool permission",
    "tool.policy.kill_switch": "Switched the kill switch",
    "tool.policy.revoke": "Removed a tool permission",
    "tool.image.download": "Downloaded a tool's image",
    "tool.settings.default": "Changed where tools run",
    "tool.settings.reset": "Reset a tool's settings",
    "tool.settings.test": "Tested a tool",
    "tool.settings.update": "Changed a tool's settings",
    "usage.export": "Exported AI usage",
  }),
);

export function actionLabel(code: string): string {
  return AUDIT_ACTIONS.get(code) ?? code;
}

export interface AuditFilters {
  action: string;
  outcome: string;
  actor: string;
  /** A calendar day, `YYYY-MM-DD`, in the reader's time zone. */
  since: string;
}

export const NO_FILTERS: AuditFilters = { action: "", outcome: "", actor: "", since: "" };

/** The query string for the audit endpoint: only the filters that are set, plus the paging. */
export function auditQuery(filters: AuditFilters, before: string | null, limit = 50): string {
  const query = new URLSearchParams({ limit: String(limit) });
  if (filters.action !== "") query.set("action", filters.action);
  if (filters.outcome !== "") query.set("outcome", filters.outcome);
  if (filters.actor.trim() !== "") query.set("actor", filters.actor.trim());
  if (filters.since !== "") {
    // Midnight where the reader is, not in UTC, so "since 1 Nov" means their 1 November.
    query.set("since", new Date(`${filters.since}T00:00:00`).toISOString());
  }
  if (before !== null) query.set("before", before);
  return query.toString();
}

/** The detail of an event as short `key: value` text for a list line. */
export function detailText(detail: Record<string, unknown> | null): string {
  if (detail === null) return "";
  return Object.entries(detail)
    .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(", ");
}

/** Where the thing an event was about is looked at, when there is a page for it. */
export function targetPage(event: AuditEvent): string | null {
  switch (event.target_type) {
    case "pentest":
      return event.target_id === null ? null : `/pentests/${event.target_id}`;
    case "methodology":
      return "/methodologies";
    case "user":
      return "/users";
    case "provider":
      return "/ai-providers";
    case "tool":
      return "/tools";
    default:
      return null;
  }
}

/** A value of an event's detail as text; lists and objects are laid out on their own lines. */
export function valueText(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}
