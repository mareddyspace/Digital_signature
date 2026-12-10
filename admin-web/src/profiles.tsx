/** The four signature profiles (Template.kind) and their badge. */
import { Badge } from "./ui";

export type Kind = "plain" | "basic" | "full" | "client";
export const KINDS: [Kind, string, string][] = [
  ["plain", "Plain text", "Only text: name, designation, company and contact details"],
  ["basic", "Basic corporate", "Company logo and essential details, no social icons"],
  ["full", "Full professional", "Logo, details, contact, social icons and branding"],
  ["client", "Client-specific", "A client's logo and approved designation, for that client only"],
];
const KIND_TONE: Record<Kind, "neutral" | "info" | "good" | "warn"> = { plain: "neutral", basic: "info", full: "good", client: "warn" };
export function KindBadge({ kind }: { kind?: Kind }) {
  const k = kind ?? "full";
  return <Badge tone={KIND_TONE[k]}>{KINDS.find(([x]) => x === k)?.[1] ?? k}</Badge>;
}
