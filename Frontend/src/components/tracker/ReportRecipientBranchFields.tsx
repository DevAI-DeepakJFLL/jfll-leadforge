import React, { useState } from 'react';
import {
  getAssigneesForReportBranch,
  isPerishableCommodity,
  JET_FREIGHT_REPORT_BRANCHES,
  JET_FREIGHT_REPORT_DIRECTORY,
  resolveBranchAndAssigneeSelection,
  resolveUniqueAssigneeForBranch,
  splitReportBranch,
  splitReportRecipient,
} from '@/types/leadTracker';

export interface ReportRecipientBranchFieldsProps {
  idPrefix: string;
  reportSentToSelect: string;
  onChangeReportSentToSelect: (value: string) => void;
  reportSentToCustom: string;
  onChangeReportSentToCustom: (value: string) => void;
  reportSentBranchSelect: string;
  onChangeReportSentBranchSelect: (value: string) => void;
  reportSentBranchCustom: string;
  onChangeReportSentBranchCustom: (value: string) => void;
  commodityCategory?: string | null;
  required?: boolean;
  compact?: boolean;
  className?: string;
}

function resolveInitialRecipientBranchState(
  toVal?: string | null,
  branchVal?: string | null,
  categoryVal?: string | null
) {
  const parsedBranch = splitReportBranch(branchVal);
  const resolvedBranchSelect =
    parsedBranch.select === 'Mumbai Branch' && isPerishableCommodity(categoryVal)
      ? 'Mumbai Branch - Perishables'
      : parsedBranch.select;
  const parsedTo = splitReportRecipient(toVal, categoryVal);
  if (!parsedTo.select && !parsedTo.custom && resolvedBranchSelect) {
    const defaultAssignee = resolveUniqueAssigneeForBranch(resolvedBranchSelect, categoryVal);
    if (defaultAssignee) {
      parsedTo.select = defaultAssignee;
    }
  }
  return {
    toSelect: parsedTo.select,
    toCustom: parsedTo.custom,
    branchSelect: resolvedBranchSelect,
    branchCustom: parsedBranch.custom,
  };
}

export function useReportRecipientBranch(
  initialTo?: string | null,
  initialBranch?: string | null,
  commodityCategory?: string | null
) {
  const [reportSentToSelect, setReportSentToSelect] = useState(
    () => resolveInitialRecipientBranchState(initialTo, initialBranch, commodityCategory).toSelect
  );
  const [reportSentToCustom, setReportSentToCustom] = useState(
    () => resolveInitialRecipientBranchState(initialTo, initialBranch, commodityCategory).toCustom
  );
  const [reportSentBranchSelect, setReportSentBranchSelect] = useState(
    () => resolveInitialRecipientBranchState(initialTo, initialBranch, commodityCategory).branchSelect
  );
  const [reportSentBranchCustom, setReportSentBranchCustom] = useState(
    () => resolveInitialRecipientBranchState(initialTo, initialBranch, commodityCategory).branchCustom
  );

  const syncFromValues = (
    toVal?: string | null,
    branchVal?: string | null,
    categoryVal?: string | null
  ) => {
    const next = resolveInitialRecipientBranchState(
      toVal,
      branchVal,
      categoryVal ?? commodityCategory
    );
    setReportSentToSelect(next.toSelect);
    setReportSentToCustom(next.toCustom);
    setReportSentBranchSelect(next.branchSelect);
    setReportSentBranchCustom(next.branchCustom);
  };

  const reset = () => {
    setReportSentToSelect('');
    setReportSentToCustom('');
    setReportSentBranchSelect('');
    setReportSentBranchCustom('');
  };

  const resolvedReportTo =
    reportSentToSelect === 'Other' ? reportSentToCustom.trim() : reportSentToSelect.trim();
  const resolvedReportBranch =
    reportSentBranchSelect === 'Other' ? reportSentBranchCustom.trim() : reportSentBranchSelect.trim();

  return {
    reportSentToSelect,
    setReportSentToSelect,
    reportSentToCustom,
    setReportSentToCustom,
    reportSentBranchSelect,
    setReportSentBranchSelect,
    reportSentBranchCustom,
    setReportSentBranchCustom,
    resolvedReportTo,
    resolvedReportBranch,
    syncFromValues,
    reset,
  };
}

/**
 * Shared Report Recipient <-> Branch dropdown pair with bidirectional auto-fill.
 * Custom text inputs remain hidden unless 'Other' is explicitly chosen.
 */
export function renderReportRecipientBranchFields({
  idPrefix,
  reportSentToSelect,
  onChangeReportSentToSelect,
  reportSentToCustom,
  onChangeReportSentToCustom,
  reportSentBranchSelect,
  onChangeReportSentBranchSelect,
  reportSentBranchCustom,
  onChangeReportSentBranchCustom,
  commodityCategory = null,
  required = false,
  compact = false,
  className = '',
}: ReportRecipientBranchFieldsProps): React.ReactElement {
  const toSelectId = `${idPrefix}-report-sent-to`;
  const toCustomId = `${idPrefix}-report-sent-to-custom`;
  const branchSelectId = `${idPrefix}-report-sent-branch`;
  const branchCustomId = `${idPrefix}-report-sent-branch-custom`;

  const branchAssignees = getAssigneesForReportBranch(reportSentBranchSelect);
  const matchedNames = new Set(branchAssignees.map((e) => e.name));
  const otherAssignees = JET_FREIGHT_REPORT_DIRECTORY.filter((e) => !matchedNames.has(e.name));

  const handleAssigneeSelectChange = (value: string) => {
    onChangeReportSentToSelect(value);
    if (value === 'Other') {
      return;
    }
    onChangeReportSentToCustom('');
    if (!value) {
      return;
    }
    const matched = JET_FREIGHT_REPORT_DIRECTORY.find((entry) => entry.name === value);
    if (matched) {
      onChangeReportSentBranchSelect(matched.branch);
      onChangeReportSentBranchCustom('');
    }
  };

  const handleBranchSelectChange = (newBranch: string) => {
    const resolved = resolveBranchAndAssigneeSelection(newBranch, commodityCategory);
    const effectiveBranch = resolved.branch || newBranch;
    onChangeReportSentBranchSelect(effectiveBranch);
    if (effectiveBranch !== 'Other') {
      onChangeReportSentBranchCustom('');
    }
    if (resolved.assignee) {
      onChangeReportSentToSelect(resolved.assignee);
      onChangeReportSentToCustom('');
      return;
    }
    // Clear stale employee from another branch while keeping 'Other' external recipients untouched
    if (reportSentToSelect && reportSentToSelect !== 'Other') {
      const stillInBranch = getAssigneesForReportBranch(effectiveBranch).some(
        (e) => e.name === reportSentToSelect
      );
      if (!stillInBranch) {
        onChangeReportSentToSelect('');
        onChangeReportSentToCustom('');
      }
    }
  };

  const labelClass = compact
    ? 'block text-[11px] font-semibold text-slate-700 mb-0.5'
    : 'block text-xs font-semibold text-slate-700 uppercase tracking-wider mb-1';
  const controlClass = compact
    ? 'w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500'
    : 'w-full text-xs px-3 py-2 border border-slate-300 rounded-md bg-white focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 outline-hidden';

  return (
    <div
      className={`grid grid-cols-1 ${compact ? 'gap-2.5' : 'sm:grid-cols-2 gap-4'} ${
        compact ? 'p-2.5 rounded-lg' : 'p-3.5 rounded-lg'
      } bg-slate-50 border border-slate-200 ${className}`}
    >
      <div>
        <label htmlFor={toSelectId} className={labelClass}>
          Report sent to{' '}
          {required ? (
            <span className="text-rose-600">*</span>
          ) : (
            <span className="text-[10px] font-normal normal-case text-slate-500">(Optional)</span>
          )}
        </label>
        <select
          id={toSelectId}
          aria-label="Report sent to"
          required={required}
          value={reportSentToSelect}
          onChange={(e) => handleAssigneeSelectChange(e.target.value)}
          className={`${controlClass} cursor-pointer`}
        >
          <option value="">
            {branchAssignees.length > 1
              ? `Select assignee in ${reportSentBranchSelect} (${branchAssignees.length})...`
              : 'Select assignee...'}
          </option>
          {branchAssignees.length > 0 && (
            <optgroup label={`${reportSentBranchSelect} Assignees`}>
              {branchAssignees.map((entry) => (
                <option key={entry.name} value={entry.name}>
                  {entry.name === entry.branch ? entry.name : `${entry.name} (${entry.branch})`}
                </option>
              ))}
            </optgroup>
          )}
          <optgroup label={branchAssignees.length > 0 ? 'Other Branches' : 'Team Directory'}>
            {otherAssignees.map((entry) => (
              <option key={entry.name} value={entry.name}>
                {entry.name === entry.branch ? entry.name : `${entry.name} (${entry.branch})`}
              </option>
            ))}
          </optgroup>
          <option value="Other">Other / External recipient...</option>
        </select>

        {reportSentToSelect === 'Other' && (
          <input
            id={toCustomId}
            aria-label="Specify external recipient name or email"
            type="text"
            maxLength={255}
            required={required}
            value={reportSentToCustom}
            onChange={(e) => onChangeReportSentToCustom(e.target.value)}
            placeholder="Recipient name or email"
            className={`mt-1.5 ${controlClass}`}
          />
        )}
      </div>

      <div>
        <label htmlFor={branchSelectId} className={labelClass}>
          Report sent to branch{' '}
          {required ? (
            <span className="text-rose-600">*</span>
          ) : (
            <span className="text-[10px] font-normal normal-case text-slate-500">(Optional)</span>
          )}
        </label>
        <select
          id={branchSelectId}
          required={required}
          value={reportSentBranchSelect}
          onChange={(e) => handleBranchSelectChange(e.target.value)}
          className={`${controlClass} cursor-pointer`}
        >
          <option value="">Select branch...</option>
          {JET_FREIGHT_REPORT_BRANCHES.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
        {branchAssignees.length > 1 && (
          <p className="mt-1 text-[11px] text-slate-600">
            {branchAssignees.length} assignees in {reportSentBranchSelect} — select from left dropdown.
          </p>
        )}
        {reportSentBranchSelect === 'Other' && (
          <input
            id={branchCustomId}
            type="text"
            maxLength={100}
            required={required}
            value={reportSentBranchCustom}
            onChange={(e) => onChangeReportSentBranchCustom(e.target.value)}
            placeholder="Specify branch"
            className={`mt-1.5 ${controlClass}`}
          />
        )}
      </div>
    </div>
  );
}

export const ReportRecipientBranchFields: React.FC<ReportRecipientBranchFieldsProps> = (props) =>
  renderReportRecipientBranchFields(props);
