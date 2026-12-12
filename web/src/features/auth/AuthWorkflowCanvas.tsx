import { FileCheck2, FileText, GitBranch, ScanLine, ShieldCheck, UserRoundCheck } from "lucide-react";
import { useTranslation } from "react-i18next";

// A two-row path keeps all six stages beside the form at any desktop width.
// It illustrates the process and never represents live run status.
export function AuthWorkflowCanvas() {
  const { t } = useTranslation();
  const nodes = [
    { x: 4, y: 4, icon: FileText, label: t("auth.workflow.sources"), index: "01" },
    { x: 234, y: 44, icon: ScanLine, label: t("auth.workflow.evidence"), index: "02" },
    { x: 464, y: 4, icon: GitBranch, label: t("auth.workflow.tailoring"), index: "03" },
    { x: 464, y: 140, icon: ShieldCheck, label: t("auth.workflow.review"), index: "04" },
    { x: 234, y: 180, icon: UserRoundCheck, label: t("auth.workflow.approval"), index: "05" },
    { x: 4, y: 140, icon: FileCheck2, label: t("auth.workflow.output"), index: "06" },
  ];
  return (
    <svg className="auth-workflow" data-slot="auth-brand-visual" viewBox="0 0 644 272" fill="none" aria-hidden="true" focusable="false">
      <g className="auth-workflow-traces">
        <path d="M180 48H194Q207 48 207 61V75Q207 88 220 88H234 M410 88H424Q437 88 437 75V61Q437 48 450 48H464 M552 92V140" />
        <path d="M464 184H450Q437 184 437 197V211Q437 224 424 224H410 M234 224H220Q207 224 207 211V197Q207 184 194 184H180" />
        <path className="auth-workflow-return" d="M322 132V180" />
      </g>
      <g className="auth-workflow-junctions">
        <circle cx="207" cy="68" r="4" /><circle cx="437" cy="68" r="4" />
        <circle cx="552" cy="116" r="4" />
        <circle cx="437" cy="204" r="4" /><circle cx="207" cy="204" r="4" />
      </g>
      {nodes.map(({ x, y, icon: Icon, label, index }) => (
        <g key={index} transform={`translate(${x} ${y})`} className={`auth-workflow-node${index === "03" ? " auth-workflow-node-core" : ""}`}>
          <rect className="auth-node-surface" width="176" height="88" rx="12" />
          <rect className="auth-node-icon-surface" x="14" y="12" width="32" height="32" rx="8" />
          <Icon x="21" y="19" width="18" height="18" className="auth-node-icon" />
          <text x="160" y="32" textAnchor="end" className="auth-node-index">{index}</text>
          <text x="14" y="68" className="auth-node-title">{label}</text>
        </g>
      ))}
    </svg>
  );
}
