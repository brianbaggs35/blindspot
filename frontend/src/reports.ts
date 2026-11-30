import type { ExportFormat, ReportTemplate } from "./api/types";

// Each template once: its words, most complete first.
const TEMPLATES: readonly { value: ReportTemplate; label: string }[] = [
  { value: "standard", label: "Standard (scope, method and the raw-results appendix)" },
  { value: "executive", label: "Executive (summary and findings only)" },
];

export const TEMPLATE_CHOICES = TEMPLATES.map(({ value, label }) => ({ value, title: label }));
export const TEMPLATE_LABELS: Record<ReportTemplate, string> = {
  standard: "Standard",
  executive: "Executive",
};

export const EXPORT_FORMATS: readonly { value: ExportFormat; label: string }[] = [
  { value: "json", label: "JSON" },
  { value: "markdown", label: "Markdown" },
  { value: "html", label: "HTML" },
  { value: "pdf", label: "PDF" },
];

/** Where a version's export of one format is offered for download. The browser downloads it
 * straight from this link (a same-origin, cookie-authenticated GET), so no JavaScript fetch is
 * needed. */
export function exportHref(reportId: string, number: number, format: ExportFormat): string {
  return `/api/reports/${reportId}/versions/${String(number)}/export?format=${format}`;
}
