import React, { useEffect, useState } from 'react';
import { Calendar, ClipboardList, Loader2, MapPin, User, X } from 'lucide-react';
import {
  ALL_TRACKER_BRANCHES,
  LeadTrackerCreatePayload,
  LeadTrackerItem,
  SalesRep,
  STANDARD_SALES_REPS,
} from '@/types/leadTracker';
import { canAssignTrackerLeadToOthers, UserSession } from '@/types/auth';
import { createTrackedLead } from '@/services/leadTrackerService';
import { useAssignableReps } from './useAssignableReps';

export interface AssignLeadModalProps {
  isOpen: boolean;
  onClose: () => void;
  onAssigned?: (lead: LeadTrackerItem) => void;
  currentUser?: UserSession | null;
  initialData: Partial<LeadTrackerCreatePayload> & { company_name: string } | null;
}

function resolveBranchForRep(repName: string, reps: SalesRep[], fallback = 'Mumbai'): string {
  const match = reps.find((r) => r.name.toLowerCase() === repName.trim().toLowerCase());
  if (!match) return fallback;
  return match.branch === 'Delhi' ? 'Delhi NCR' : match.branch || fallback;
}

export const AssignLeadModal: React.FC<AssignLeadModalProps> = ({
  isOpen,
  onClose,
  onAssigned,
  currentUser,
  initialData,
}) => {
  const canAssignOthers = canAssignTrackerLeadToOthers(currentUser);
  const selfName = currentUser?.name || currentUser?.email?.split('@')[0] || 'Sales User';
  const selfEmail = currentUser?.email || '';

  const reps = useAssignableReps(isOpen && canAssignOthers);
  const [assignedTo, setAssignedTo] = useState<string>(selfName);
  const [branch, setBranch] = useState<string>('Mumbai');
  const [country, setCountry] = useState<string>('');
  const [nextFollowupDate, setNextFollowupDate] = useState<string>('');
  const [notes, setNotes] = useState<string>('');
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen || !initialData) return;

    const defaultRep = initialData.assigned_to || STANDARD_SALES_REPS[0]?.name || selfName;
    const initialRep = canAssignOthers ? defaultRep : selfName;
    setAssignedTo(initialRep);
    setBranch(initialData.branch || resolveBranchForRep(initialRep, [...STANDARD_SALES_REPS], 'Mumbai Branch'));
    setCountry(initialData.country || '');
    setNextFollowupDate(initialData.next_followup_date || '');
    setNotes(initialData.feedback_notes || '');
    setError(null);
    setIsSaving(false);
  }, [isOpen, initialData, canAssignOthers, selfName]);

  useEffect(() => {
    if (isOpen && initialData && !initialData.branch) {
      setBranch(resolveBranchForRep(assignedTo, reps, 'Mumbai Branch'));
    }
  }, [isOpen, initialData, assignedTo, reps]);

  useEffect(() => {
    if (!isOpen || typeof window === 'undefined') return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !initialData) return null;

  const selectedRepObj = reps.find((r) => r.name.toLowerCase() === assignedTo.trim().toLowerCase());
  const matchesInitialAssignee =
    assignedTo.trim().toLowerCase() === (initialData.assigned_to || '').trim().toLowerCase();
  const assignedToEmail = canAssignOthers
    ? selectedRepObj?.email || (matchesInitialAssignee ? initialData.assigned_to_email || null : null)
    : selfEmail || null;

  const handleAssigneeChange = (nextName: string) => {
    setAssignedTo(nextName);
    const matchedBranch = resolveBranchForRep(nextName, reps, '');
    if (matchedBranch) {
      setBranch(matchedBranch);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assignedTo.trim()) {
      setError('Please select a user to assign this lead to.');
      return;
    }

    setIsSaving(true);
    setError(null);

    try {
      const payload: LeadTrackerCreatePayload = {
        ...initialData,
        company_name: initialData.company_name,
        assigned_to: canAssignOthers ? assignedTo.trim() : selfName,
        assigned_to_email: assignedToEmail,
        assigned_by: selfName,
        branch: branch || 'Mumbai',
        country: country.trim() || initialData.country || null,
        status: initialData.status || 'Assigned',
        next_followup_date: nextFollowupDate || null,
        feedback_notes: notes.trim() || null,
      };
      const created = await createTrackedLead(payload);
      onAssigned?.(created);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to assign lead.');
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div
        className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="assign-lead-modal-title"
        className="relative z-10 w-full max-w-md bg-white rounded-2xl border border-slate-200 shadow-2xl overflow-hidden text-slate-900"
      >
        <div className="px-5 py-4 border-b border-slate-200 bg-slate-50 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-amber-100 text-amber-700 flex items-center justify-center shrink-0">
              <ClipboardList className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h2 id="assign-lead-modal-title" className="text-sm font-bold text-slate-900 truncate">
                Assign Lead to User
              </h2>
              <p className="text-[11px] text-slate-500 truncate">
                {initialData.lead_source || initialData.linked_entity_type || 'Lead Tracker'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close assign modal"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/70 transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div>
            <label htmlFor="assign-company-input" className="block text-xs font-semibold text-slate-700 mb-1">
              Company
            </label>
            <input
              id="assign-company-input"
              type="text"
              readOnly
              value={initialData.company_name}
              className="w-full px-3 py-2 text-xs bg-slate-100 border border-slate-200 rounded-lg text-slate-700 font-semibold"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="assign-user-select" className="block text-xs font-semibold text-slate-700 mb-1">
                <span className="inline-flex items-center gap-1">
                  <User className="w-3.5 h-3.5 text-slate-400" />
                  Assign To
                </span>
              </label>
              {canAssignOthers ? (
                <select
                  id="assign-user-select"
                  value={assignedTo}
                  onChange={(e) => handleAssigneeChange(e.target.value)}
                  className="w-full px-2.5 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-amber-500"
                >
                  {reps.map((rep) => (
                    <option key={`${rep.email}-${rep.name}`} value={rep.name}>
                      {rep.name} ({rep.branch})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id="assign-user-select"
                  type="text"
                  readOnly
                  value={selfName}
                  className="w-full px-2.5 py-2 text-xs bg-slate-100 border border-slate-200 rounded-lg text-slate-700"
                />
              )}
            </div>

            <div>
              <label htmlFor="assign-branch-select" className="block text-xs font-semibold text-slate-700 mb-1">
                <span className="inline-flex items-center gap-1">
                  <MapPin className="w-3.5 h-3.5 text-slate-400" />
                  Branch
                </span>
              </label>
              <select
                id="assign-branch-select"
                value={branch}
                onChange={(e) => setBranch(e.target.value)}
                className="w-full px-2.5 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-amber-500"
              >
                {ALL_TRACKER_BRANCHES.map((b) => (
                  <option key={b} value={b}>
                    {b}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="assign-country-input" className="block text-xs font-semibold text-slate-700 mb-1">
              Country (Optional)
            </label>
            <input
              id="assign-country-input"
              type="text"
              maxLength={100}
              value={country}
              onChange={(e) => setCountry(e.target.value)}
              placeholder="e.g. India, Brazil, Turkey"
              className="w-full px-2.5 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-amber-500"
            />
          </div>

          <div>
            <label htmlFor="assign-followup-input" className="block text-xs font-semibold text-slate-700 mb-1">
              <span className="inline-flex items-center gap-1">
                <Calendar className="w-3.5 h-3.5 text-slate-400" />
                Next Follow-up Date (Optional)
              </span>
            </label>
            <input
              id="assign-followup-input"
              type="date"
              value={nextFollowupDate}
              onChange={(e) => setNextFollowupDate(e.target.value)}
              className="w-full px-3 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-amber-500"
            />
          </div>

          <div>
            <label htmlFor="assign-notes-input" className="block text-xs font-semibold text-slate-700 mb-1">
              Assignment Note (Optional)
            </label>
            <textarea
              id="assign-notes-input"
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Share target lanes, context, or urgency for the assignee..."
              className="w-full px-3 py-2 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-amber-500 resize-none"
            />
          </div>

          {error && (
            <div role="alert" className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
              {error}
            </div>
          )}

          <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-100 transition-colors cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold bg-amber-500 hover:bg-amber-600 text-white shadow-2xs transition-colors disabled:opacity-60 cursor-pointer"
            >
              {isSaving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>Confirm Assignment</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
