import React from 'react';
import { Download, Loader2 } from 'lucide-react';
import { isViewerUser, resolveCanExportCsv, RbacUserLike } from '@/types/auth';

export interface ExportCsvButtonProps {
  onClick?: () => void | Promise<void>;
  isExporting?: boolean;
  disabled?: boolean;
  currentUser?: RbacUserLike;
  isViewer?: boolean;
  canExportCsv?: boolean;
  title?: string;
  label?: string;
  shortLabel?: string;
  className?: string;
}

/**
 * Shared CSV/Excel export button with RBAC Viewer/Export permission guard.
 */
export const ExportCsvButton: React.FC<ExportCsvButtonProps> = ({
  onClick,
  isExporting = false,
  disabled = false,
  currentUser,
  isViewer,
  canExportCsv,
  title = 'Export displayed records to clean CSV (Excel-compatible)',
  label = 'Export CSV',
  shortLabel = 'Export',
  className = '',
}) => {
  const isViewerRole = Boolean(isViewer || isViewerUser(currentUser));
  const canExport = resolveCanExportCsv(currentUser, canExportCsv, isViewer);
  const isDisabled = disabled || isExporting || !canExport;

  return (
    <button
      type="button"
      onClick={!canExport || isDisabled ? undefined : onClick}
      disabled={isDisabled}
      className={`h-8 px-2.5 sm:px-3 rounded-md border font-medium flex items-center space-x-1.5 transition-colors text-xs shadow-2xs whitespace-nowrap ${
        !canExport
          ? 'border-slate-200 text-slate-400 bg-slate-100 cursor-not-allowed opacity-60'
          : 'border-slate-200 text-slate-700 bg-white hover:bg-slate-50 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed'
      } ${className}`}
      title={
        isViewerRole
          ? 'Viewing Mode · Contact Admin for Export Privileges'
          : !canExport
          ? 'CSV export permission required · Contact Admin'
          : title
      }
      aria-label={label}
    >
      {isExporting ? (
        <Loader2 className="w-3.5 h-3.5 animate-spin text-apollo" />
      ) : (
        <Download className="w-3.5 h-3.5 text-slate-600" />
      )}
      <span className="hidden sm:inline">{isExporting ? 'Exporting...' : label}</span>
      <span className="sm:hidden">{isExporting ? '...' : shortLabel}</span>
    </button>
  );
};
