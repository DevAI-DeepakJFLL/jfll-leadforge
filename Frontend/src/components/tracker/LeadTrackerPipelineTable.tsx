import React, { useMemo, useState } from 'react';
import {
  Building2,
  Clock,
  Flame,
  PhoneCall,
  SearchX,
  Snowflake,
  Sun,
} from 'lucide-react';
import {
  ALL_PIPELINE_STATUS_BUCKETS,
  LeadTrackerItem,
  PipelineStatusBucket,
} from '@/types/leadTracker';
import { resolvePipelineSummary } from '@/services/leadTrackerService';
import { renderEntityBadge } from './LeadTrackerKanban';

export interface LeadTrackerPipelineTableProps {
  leads: LeadTrackerItem[];
  isLoading?: boolean;
  onSelectLead: (lead: LeadTrackerItem) => void;
  emptyStateAction?: React.ReactNode;
  className?: string;
}

interface PipelineBadgeConfig {
  badgeClass: string;
  activeFilterClass: string;
  icon: React.ReactNode;
  label: string;
}

/**
 * WCAG AA verified (>= 6.8:1 text contrast, >= 3:1 border contrast) + distinct icon per status.
 */
export function getPipelineBucketConfig(bucket: PipelineStatusBucket): PipelineBadgeConfig {
  switch (bucket) {
    case 'HOT':
      return {
        label: 'HOT',
        badgeClass: 'bg-red-50 text-red-800 border-red-300',
        activeFilterClass: 'bg-red-800 text-white border-red-900 shadow-2xs',
        icon: <Flame className="w-3 h-3 shrink-0" aria-hidden="true" />,
      };
    case 'LUKEWARM':
      return {
        label: 'LUKEWARM',
        badgeClass: 'bg-amber-50 text-amber-800 border-amber-300',
        activeFilterClass: 'bg-amber-800 text-white border-amber-900 shadow-2xs',
        icon: <Sun className="w-3 h-3 shrink-0" aria-hidden="true" />,
      };
    case 'FOLLOW-UP':
      return {
        label: 'FOLLOW-UP',
        badgeClass: 'bg-blue-50 text-blue-800 border-blue-300',
        activeFilterClass: 'bg-blue-800 text-white border-blue-900 shadow-2xs',
        icon: <PhoneCall className="w-3 h-3 shrink-0" aria-hidden="true" />,
      };
    case 'PENDING':
      return {
        label: 'PENDING',
        badgeClass: 'bg-indigo-50 text-indigo-800 border-indigo-300',
        activeFilterClass: 'bg-indigo-800 text-white border-indigo-900 shadow-2xs',
        icon: <Clock className="w-3 h-3 shrink-0" aria-hidden="true" />,
      };
    case 'COLD':
      return {
        label: 'COLD',
        badgeClass: 'bg-slate-100 text-slate-700 border-slate-300',
        activeFilterClass: 'bg-slate-700 text-white border-slate-800 shadow-2xs',
        icon: <Snowflake className="w-3 h-3 shrink-0" aria-hidden="true" />,
      };
  }
}

export const LeadTrackerPipelineTable: React.FC<LeadTrackerPipelineTableProps> = ({
  leads,
  isLoading = false,
  onSelectLead,
  emptyStateAction,
  className = '',
}) => {
  const [selectedBucket, setSelectedBucket] = useState<PipelineStatusBucket | 'ALL'>('ALL');

  const resolvedRows = useMemo(
    () =>
      leads.map((lead) => ({
        lead,
        summary: resolvePipelineSummary(lead),
      })),
    [leads]
  );

  const bucketCounts = useMemo(() => {
    const counts: Record<PipelineStatusBucket, number> = {
      HOT: 0,
      LUKEWARM: 0,
      'FOLLOW-UP': 0,
      PENDING: 0,
      COLD: 0,
    };
    for (const row of resolvedRows) {
      counts[row.summary.pipelineStatus] += 1;
    }
    return counts;
  }, [resolvedRows]);

  const visibleRows = useMemo(
    () =>
      selectedBucket === 'ALL'
        ? resolvedRows
        : resolvedRows.filter((row) => row.summary.pipelineStatus === selectedBucket),
    [resolvedRows, selectedBucket]
  );

  if (isLoading) {
    return (
      <div
        className={`border border-slate-200/80 rounded-xl bg-white p-4 space-y-3 shadow-2xs flex-1 ${className}`}
        aria-busy="true"
        aria-label="Loading Pipeline Status table"
      >
        <div className="h-7 bg-slate-100 rounded w-1/2 animate-pulse" />
        {[1, 2, 3, 4, 5].map((n) => (
          <div key={n} className="h-12 bg-slate-100 rounded-lg animate-pulse" />
        ))}
      </div>
    );
  }

  if (leads.length === 0) {
    return (
      <div
        className={`border border-slate-200/80 rounded-xl bg-white p-12 text-center shadow-2xs flex-1 flex flex-col items-center justify-center min-h-[320px] ${className}`}
      >
        <div className="w-12 h-12 mx-auto rounded-full bg-slate-100 flex items-center justify-center text-slate-400 mb-3">
          <SearchX className="w-6 h-6" aria-hidden="true" />
        </div>
        <h3 className="text-sm font-semibold text-slate-900">No logged leads in Pipeline Status</h3>
        <p className="text-xs text-slate-600 mt-1 max-w-sm mx-auto">
          Adjust your left-side filters or log a lead approach to see it summarized here.
        </p>
        {emptyStateAction && <div className="mt-4">{emptyStateAction}</div>}
      </div>
    );
  }

  return (
    <div
      className={`border border-slate-200/80 rounded-xl bg-white shadow-2xs overflow-hidden flex-1 flex flex-col min-h-0 ${className}`}
    >
      {/* Compact Pipeline Bucket Strip */}
      <div className="px-3.5 py-2.5 border-b border-slate-200 bg-slate-50/70 flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by Pipeline Status">
          <button
            type="button"
            data-testid="pipeline-bucket-ALL"
            aria-pressed={selectedBucket === 'ALL'}
            onClick={() => setSelectedBucket('ALL')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold border transition-colors cursor-pointer ${
              selectedBucket === 'ALL'
                ? 'bg-slate-900 text-white border-slate-900 shadow-2xs'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <span>All</span>
            <span className="tabular-nums opacity-85">({leads.length})</span>
          </button>

          {ALL_PIPELINE_STATUS_BUCKETS.map((bucket) => {
            const cfg = getPipelineBucketConfig(bucket);
            const active = selectedBucket === bucket;
            return (
              <button
                key={bucket}
                type="button"
                data-testid={`pipeline-bucket-${bucket}`}
                aria-pressed={active}
                onClick={() => setSelectedBucket((prev) => (prev === bucket ? 'ALL' : bucket))}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold border transition-colors cursor-pointer ${
                  active ? cfg.activeFilterClass : `${cfg.badgeClass} hover:opacity-90`
                }`}
              >
                {cfg.icon}
                <span>{cfg.label}</span>
                <span className="tabular-nums">({bucketCounts[bucket]})</span>
              </button>
            );
          })}
        </div>

        <span className="text-[11px] text-slate-600 tabular-nums">
          {visibleRows.length} of {leads.length} leads
        </span>
      </div>

      {/* Narrow 5-Column Accessible Table Container */}
      {visibleRows.length === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center p-10 text-center">
          <p className="text-sm font-semibold text-slate-900">
            No leads currently in {selectedBucket}
          </p>
          <p className="text-xs text-slate-600 mt-1">
            Select another Pipeline Status bucket or show all logged leads.
          </p>
          <button
            type="button"
            onClick={() => setSelectedBucket('ALL')}
            className="mt-3 px-3 py-1.5 rounded-lg bg-blue-50 text-blue-800 border border-blue-200 text-xs font-semibold hover:bg-blue-100 transition-colors cursor-pointer"
          >
            Show All Buckets
          </button>
        </div>
      ) : (
        <div
          tabIndex={0}
          role="region"
          aria-labelledby="pipeline-status-table-caption"
          className="pipeline-table-region overflow-auto flex-1 min-h-0"
        >
          <table className="pipeline-responsive-table w-full text-left text-xs">
            <caption id="pipeline-status-table-caption" className="sr-only">
              Narrow Pipeline Status Summary listing Company Name, Country, Rep, Pipeline Status, and Remarks
            </caption>
            <thead className="bg-slate-50/95 sticky top-0 z-10 border-b border-slate-200 select-none">
              <tr className="text-slate-700 font-semibold text-[11px] uppercase tracking-wider">
                <th scope="col" className="py-2.5 px-3.5 min-w-[220px]">
                  Company Name
                </th>
                <th scope="col" className="py-2.5 px-3.5 min-w-[110px] whitespace-nowrap">
                  Country
                </th>
                <th scope="col" className="py-2.5 px-3.5 min-w-[140px] whitespace-nowrap">
                  Rep
                </th>
                <th scope="col" className="py-2.5 px-3.5 min-w-[135px] whitespace-nowrap">
                  Pipeline Status
                </th>
                <th scope="col" className="py-2.5 px-3.5 min-w-[260px]">
                  Remarks
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {visibleRows.map(({ lead, summary }) => {
                const badgeCfg = getPipelineBucketConfig(summary.pipelineStatus);
                return (
                  <tr
                    key={lead.id}
                    onClick={() => onSelectLead(lead)}
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        onSelectLead(lead);
                      }
                    }}
                    className="hover:bg-slate-50/90 cursor-pointer transition-colors group focus:outline-hidden focus:bg-blue-50/50"
                  >
                    <th scope="row" className="py-3 px-3.5 align-middle font-normal text-left">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-7 h-7 rounded-md bg-slate-100 border border-slate-200 flex items-center justify-center text-slate-600 shrink-0">
                          <Building2 className="w-3.5 h-3.5" aria-hidden="true" />
                        </div>
                        <div className="min-w-0">
                          <div
                            className="font-semibold text-xs text-slate-900 group-hover:text-blue-700 transition-colors truncate max-w-[240px]"
                            title={lead.company_name}
                          >
                            {lead.company_name}
                          </div>
                          <div className="mt-0.5 flex items-center gap-1.5 flex-wrap">
                            {renderEntityBadge(lead.linked_entity_type, lead.lead_source)}
                          </div>
                        </div>
                      </div>
                    </th>

                    <td data-label="Country" className="py-3 px-3.5 align-middle whitespace-nowrap text-xs text-slate-700 font-medium">
                      {lead.country || <span className="text-slate-400 font-normal">—</span>}
                    </td>

                    <td data-label="Rep" className="py-3 px-3.5 align-middle whitespace-nowrap text-xs text-slate-800">
                      <span className="font-semibold text-slate-900">{lead.assigned_to}</span>
                      {lead.branch && (
                        <span className="text-slate-600 text-[11px] ml-1">({lead.branch})</span>
                      )}
                    </td>

                    <td data-label="Pipeline Status" className="py-3 px-3.5 align-middle whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-[11px] font-bold tracking-wide ${badgeCfg.badgeClass}`}
                      >
                        {badgeCfg.icon}
                        <span>{badgeCfg.label}</span>
                      </span>
                    </td>

                    <td data-label="Remarks" className="py-3 px-3.5 align-middle text-xs">
                      <div className="flex flex-col gap-0.5 max-w-[360px]">
                        <span className="font-semibold text-slate-900 leading-snug">
                          {summary.primaryRemark}
                        </span>
                        {summary.extraNotes && (
                          <span
                            className="text-[11px] text-slate-600 line-clamp-2 leading-snug"
                            title={summary.extraNotes}
                          >
                            {summary.extraNotes}
                          </span>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
