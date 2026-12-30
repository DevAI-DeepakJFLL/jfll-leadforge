import React from 'react';
import {
  getAssigneesForReportBranch,
  JET_FREIGHT_REPORT_BRANCHES,
  JET_FREIGHT_REPORT_DIRECTORY,
  resolveReportBranchForAssignee,
  resolveUniqueAssigneeForBranch,
} from '@/types/leadTracker';

export interface ReportRecipientBranchFieldsProps {
  idPrefix: string;
  reportSentTo: string;
  onChangeReportSentTo: (value: string) => void;
  reportSentBranchSelect: string;
  onChangeReportSentBranchSelect: (value: string) => void;
  reportSentBranchCustom: string;
  onChangeReportSentBranchCustom: (value: string) => void;
  required?: boolean;
  compact?: boolean;
  className?: string;
}

/**
 * Shared Report Recipient <-> Branch fields with bidirectional auto-fill.
 */
export function renderReportRecipientBranchFields({
  idPrefix,
  reportSentTo,
  onChangeReportSentTo,
  reportSentBranchSelect,
  onChangeReportSentBranchSelect,
  reportSentBranchCustom,
  onChangeReportSentBranchCustom,
  required = false,
  compact = false,
  className = '',
}: ReportRecipientBranchFieldsProps): React.ReactElement {
  const toInputId = `${idPrefix}-report-sent-to`;
  const assigneeSelectId = `${idPrefix}-report-sent-assignee`;
  const branchSelectId = `${idPrefix}-report-sent-branch`;
  const branchCustomId = `${idPrefix}-report-sent-branch-custom`;
  const datalistId = `${idPrefix}-report-sent-datalist`;

  const cleanTo = reportSentTo.trim().toLowerCase();
  const selectedDirectoryEntry = cleanTo
    ? JET_FREIGHT_REPORT_DIRECTORY.find(
        (entry) =>
          entry.name.toLowerCase() === cleanTo ||
          (entry.email && entry.email.toLowerCase() === cleanTo)
      ) || null
    : null;

  const branchAssignees = getAssigneesForReportBranch(reportSentBranchSelect);
  const matchedNames = new Set(branchAssignees.map((e) => e.name));
  const otherAssignees = JET_FREIGHT_REPORT_DIRECTORY.filter((e) => !matchedNames.has(e.name));

  const handleAssigneeSelectChange = (value: string) => {
    if (!value) {
      onChangeReportSentTo('');
      return;
    }
    const matched = JET_FREIGHT_REPORT_DIRECTORY.find((entry) => entry.name === value);
    onChangeReportSentTo(value);
    if (matched) {
      onChangeReportSentBranchSelect(matched.branch);
      onChangeReportSentBranchCustom('');
    }
  };

  const handleToInputChange = (value: string) => {
    onChangeReportSentTo(value);
    const mappedBranch = resolveReportBranchForAssignee(value);
    if (mappedBranch) {
      onChangeReportSentBranchSelect(mappedBranch);
      onChangeReportSentBranchCustom('');
    }
  };

  const handleBranchSelectChange = (newBranch: string) => {
    onChangeReportSentBranchSelect(newBranch);
    if (newBranch !== 'Other') {
      onChangeReportSentBranchCustom('');
    }
    const uniqueAssignee = resolveUniqueAssigneeForBranch(newBranch);
    if (uniqueAssignee) {
      onChangeReportSentTo(uniqueAssignee);
      return;
    }
    // Clear stale employee from another branch while keeping external/custom recipients untouched
    if (selectedDirectoryEntry) {
      const stillInBranch = getAssigneesForReportBranch(newBranch).some(
        (e) => e.name === selectedDirectoryEntry.name
      );
      if (!stillInBranch) {
        onChangeReportSentTo('');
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
        <label htmlFor={assigneeSelectId} className={labelClass}>
          Report sent to{' '}
          {required ? (
            <span className="text-rose-600">*</span>
          ) : (
            <span className="text-[10px] font-normal normal-case text-slate-500">(Optional)</span>
          )}
        </label>
        <div className="space-y-1.5">
          <select
            id={assigneeSelectId}
            aria-label="Report sent to assignee"
            value={selectedDirectoryEntry ? selectedDirectoryEntry.name : ''}
            onChange={(e) => handleAssigneeSelectChange(e.target.value)}
            className={`${controlClass} cursor-pointer`}
          >
            <option value="">
              {branchAssignees.length > 1
                ? `Select assignee in ${reportSentBranchSelect} (${branchAssignees.length})...`
                : 'Select team assignee (or type below)...'}
            </option>
            {branchAssignees.length > 0 && (
              <optgroup label={`${reportSentBranchSelect} Assignees`}>
                {branchAssignees.map((entry) => (
                  <option key={entry.name} value={entry.name}>
                    {entry.name} ({entry.branch})
                  </option>
                ))}
              </optgroup>
            )}
            <optgroup label={branchAssignees.length > 0 ? 'Other Branches' : 'Team Directory'}>
              {otherAssignees.map((entry) => (
                <option key={entry.name} value={entry.name}>
                  {entry.name} ({entry.branch})
                </option>
              ))}
            </optgroup>
          </select>

          <input
            id={toInputId}
            aria-label="Report sent to recipient name or email"
            type="text"
            maxLength={255}
            required={required}
            list={datalistId}
            value={reportSentTo}
            onChange={(e) => handleToInputChange(e.target.value)}
            placeholder="Assignee or external recipient name / email"
            className={controlClass}
          />
          <datalist id={datalistId}>
            {JET_FREIGHT_REPORT_DIRECTORY.map((entry) => (
              <option key={entry.name} value={entry.name}>
                {entry.branchLabel}
              </option>
            ))}
          </datalist>
        </div>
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
            {branchAssignees.length} assignees in {reportSentBranchSelect} — pick from list on the left.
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
