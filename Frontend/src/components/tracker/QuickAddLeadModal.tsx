import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Building2,
  Calendar,
  Loader2,
  Mail,
  MapPin,
  Phone,
  Plus,
  User,
  X,
} from 'lucide-react';
import {
  ALL_LEAD_SOURCES,
  ALL_TRACKER_BRANCHES,
  ALL_TRANSPORT_MODES,
  DuplicateLeadMatch,
  JET_FREIGHT_REPORT_BRANCHES,
  LeadTrackerCreatePayload,
  LeadTrackerItem,
  STANDARD_SALES_REPS,
  TrackerStatus,
  TransportMode,
} from '@/types/leadTracker';
import { canAssignTrackerLeadToOthers, UserSession } from '@/types/auth';
import {
  checkDuplicateTrackerLead,
  createTrackedLead,
} from '@/services/leadTrackerService';
import { useDebounce } from '@/hooks/useDebounce';
import { useAssignableReps } from './useAssignableReps';

export interface QuickAddLeadModalProps {
  isOpen: boolean;
  onClose: () => void;
  onCreated?: (lead: LeadTrackerItem) => void;
  currentUser?: UserSession | null;
}

function getDefaultBranchForUser(user?: UserSession | null): string {
  if (!user?.name) return 'Mumbai';
  const match = STANDARD_SALES_REPS.find(
    (r) =>
      r.name.toLowerCase() === user.name.trim().toLowerCase() ||
      r.email.toLowerCase() === user.email.trim().toLowerCase()
  );
  if (!match) return 'Mumbai';
  return match.branch === 'Delhi' ? 'Delhi NCR' : match.branch;
}

export const QuickAddLeadModal: React.FC<QuickAddLeadModalProps> = ({
  isOpen,
  onClose,
  onCreated,
  currentUser,
}) => {
  const companyInputRef = useRef<HTMLInputElement>(null);
  const canAssignOthers = canAssignTrackerLeadToOthers(currentUser);

  const [companyName, setCompanyName] = useState('');
  const [country, setCountry] = useState('');
  const [contactPerson, setContactPerson] = useState('');
  const [contactPhone, setContactPhone] = useState('');
  const [contactEmail, setContactEmail] = useState('');
  const [notes, setNotes] = useState('');
  const [branch, setBranch] = useState(() => getDefaultBranchForUser(currentUser));
  const [leadSource, setLeadSource] = useState<string>('Cold Call');
  const [transportMode, setTransportMode] = useState<TransportMode>('Air Freight');
  const [nextFollowupDate, setNextFollowupDate] = useState('');
  const [initialStatus, setInitialStatus] = useState<TrackerStatus>('Contacted');
  const [reportSentTo, setReportSentTo] = useState('');
  const [reportSentBranchSelect, setReportSentBranchSelect] = useState('');
  const [reportSentBranchCustom, setReportSentBranchCustom] = useState('');

  // Admin / Coordinator-only assignment selector
  const assignableReps = useAssignableReps(isOpen && canAssignOthers);
  const [assignedTo, setAssignedTo] = useState(
    currentUser?.name || STANDARD_SALES_REPS[0]?.name || 'Snehal Birje'
  );

  const [duplicateMatches, setDuplicateMatches] = useState<DuplicateLeadMatch[]>([]);
  const [isSaving, setIsSaving] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const debouncedCompany = useDebounce(companyName, 300);

  // Reset form each time modal opens
  useEffect(() => {
    if (!isOpen) return;
    setCompanyName('');
    setCountry('');
    setContactPerson('');
    setContactPhone('');
    setContactEmail('');
    setNotes('');
    setBranch(getDefaultBranchForUser(currentUser));
    setLeadSource('Cold Call');
    setTransportMode('Air Freight');
    setNextFollowupDate('');
    setInitialStatus('Contacted');
    setReportSentTo('');
    setReportSentBranchSelect('');
    setReportSentBranchCustom('');
    setAssignedTo(currentUser?.name || STANDARD_SALES_REPS[0]?.name || 'Snehal Birje');
    setDuplicateMatches([]);
    setErrorMessage(null);

    const timer = setTimeout(() => {
      companyInputRef.current?.focus();
    }, 50);
    return () => clearTimeout(timer);
  }, [isOpen, currentUser, canAssignOthers]);

  // Escape key close
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isSaving) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, isSaving, onClose]);

  // Soft duplicate warning check
  useEffect(() => {
    let active = true;
    const term = debouncedCompany.trim();
    if (!isOpen || term.length < 2) {
      setDuplicateMatches([]);
      return;
    }

    checkDuplicateTrackerLead(term)
      .then((res) => {
        if (active) setDuplicateMatches(res.matches || []);
      })
      .catch(() => {
        if (active) setDuplicateMatches([]);
      });

    return () => {
      active = false;
    };
  }, [debouncedCompany, isOpen]);

  if (!isOpen) return null;

  const handleQuickFollowup = (daysAhead: number) => {
    const d = new Date();
    d.setDate(d.getDate() + daysAhead);
    setNextFollowupDate(d.toISOString().slice(0, 10));
  };

  const isReportSent = initialStatus === 'Report Sent';
  const resolvedReportBranch =
    reportSentBranchSelect === 'Other' ? reportSentBranchCustom.trim() : reportSentBranchSelect.trim();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanCompany = companyName.trim();
    if (!cleanCompany) {
      setErrorMessage('Company name is required.');
      companyInputRef.current?.focus();
      return;
    }

    if (contactEmail.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contactEmail.trim())) {
      setErrorMessage('Please enter a valid email address.');
      return;
    }

    if (isReportSent) {
      if (!reportSentTo.trim()) {
        setErrorMessage("Please enter who the report was sent to ('Report sent to').");
        return;
      }
      if (!resolvedReportBranch) {
        setErrorMessage('Please select or enter which branch the report was sent to.');
        return;
      }
    }

    setIsSaving(true);
    setErrorMessage(null);

    const selectedRep = assignableReps.find(
      (r) => r.name.toLowerCase() === assignedTo.trim().toLowerCase()
    );

    const payload: LeadTrackerCreatePayload = {
      company_name: cleanCompany,
      country: country.trim() || null,
      contact_person: contactPerson.trim() || null,
      contact_phone: contactPhone.trim() || null,
      contact_email: contactEmail.trim() || null,
      feedback_notes: notes.trim() || null,
      branch,
      lead_source: leadSource,
      transport_mode: transportMode,
      next_followup_date: nextFollowupDate || null,
      status: initialStatus,
      ...(isReportSent
        ? {
            report_sent_to: reportSentTo.trim(),
            report_sent_branch: resolvedReportBranch,
          }
        : {}),
      routing_type: 'Not Specified',
      linked_entity_type: 'custom',
      ...(canAssignOthers
        ? {
            assigned_to: assignedTo,
            assigned_to_email: selectedRep?.email ?? null,
          }
        : {}),
    };

    try {
      const created = await createTrackedLead(payload, { requireRemoteSync: true });
      onCreated?.(created);
      onClose();
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : 'Failed to save lead to the AWS database.'
      );
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/55 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="quick-add-lead-title"
      onClick={() => !isSaving && onClose()}
    >
      <div
        className="w-full max-w-lg rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden flex flex-col max-h-[92vh]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-200 bg-slate-50/90 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-blue-50 border border-blue-200 text-blue-600 flex items-center justify-center shrink-0">
              <Building2 className="w-4.5 h-4.5" />
            </div>
            <div>
              <h2 id="quick-add-lead-title" className="text-sm font-bold text-slate-900">
                Add New Lead
              </h2>
              <p className="text-xs text-slate-500">
                Quick-entry into AWS Lead Database · Assigned to {canAssignOthers ? assignedTo : currentUser?.name || 'You'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isSaving}
            aria-label="Close Add New Lead modal"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/70 transition-colors cursor-pointer disabled:opacity-40"
          >
            <X className="w-4.5 h-4.5" />
          </button>
        </div>

        {/* Form Body */}
        <form onSubmit={handleSubmit} className="p-5 space-y-4 overflow-y-auto">
          {errorMessage && (
            <div
              role="alert"
              className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-start gap-2"
            >
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
              <span>{errorMessage}</span>
            </div>
          )}

          {/* 1. Company Name (Required) */}
          <div>
            <label
              htmlFor="quick-lead-company"
              className="block text-xs font-semibold text-slate-700 mb-1"
            >
              Company Name <span className="text-rose-500">*</span>
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="sm:col-span-2">
                <input
                  ref={companyInputRef}
                  id="quick-lead-company"
                  type="text"
                  required
                  maxLength={255}
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                  placeholder="e.g. Acme Pharmaceuticals Pvt Ltd"
                  className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 bg-white text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
                />
              </div>
              <div>
                <input
                  id="quick-lead-country"
                  type="text"
                  maxLength={100}
                  value={country}
                  onChange={(e) => setCountry(e.target.value)}
                  aria-label="Country"
                  placeholder="Country (e.g. India)"
                  className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 bg-white text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
                />
              </div>
            </div>

            {duplicateMatches.length > 0 && (
              <div className="mt-2 p-2.5 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900 space-y-1">
                <div className="font-semibold flex items-center gap-1.5 text-amber-800">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                  <span>Similar company already exists in Lead Database:</span>
                </div>
                <ul className="space-y-0.5 pl-5 list-disc text-[11px] text-amber-800">
                  {duplicateMatches.slice(0, 3).map((m) => (
                    <li key={m.id}>
                      <strong>{m.company_name}</strong> · {m.assigned_to} ({m.branch}) · {m.status}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {/* 2-4. Primary Contact */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label
                htmlFor="quick-lead-person"
                className="block text-xs font-medium text-slate-600 mb-1"
              >
                Contact Person
              </label>
              <div className="relative">
                <User className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="quick-lead-person"
                  type="text"
                  maxLength={255}
                  value={contactPerson}
                  onChange={(e) => setContactPerson(e.target.value)}
                  placeholder="Full name"
                  className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg border border-slate-300 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="quick-lead-phone"
                className="block text-xs font-medium text-slate-600 mb-1"
              >
                Phone
              </label>
              <div className="relative">
                <Phone className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="quick-lead-phone"
                  type="tel"
                  maxLength={64}
                  value={contactPhone}
                  onChange={(e) => setContactPhone(e.target.value)}
                  placeholder="+91 98200..."
                  className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg border border-slate-300 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="quick-lead-email"
                className="block text-xs font-medium text-slate-600 mb-1"
              >
                Email
              </label>
              <div className="relative">
                <Mail className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="quick-lead-email"
                  type="email"
                  maxLength={255}
                  value={contactEmail}
                  onChange={(e) => setContactEmail(e.target.value)}
                  placeholder="name@company.com"
                  className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg border border-slate-300 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>
          </div>

          {/* 5. Single Notes Box */}
          <div>
            <label
              htmlFor="quick-lead-notes"
              className="block text-xs font-medium text-slate-600 mb-1"
            >
              Notes (Lane, Cargo, Call Context)
            </label>
            <textarea
              id="quick-lead-notes"
              rows={2}
              maxLength={4000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="e.g. Ships 2x40HC/month Nhava Sheva to Istanbul, asked for rate card..."
              className="w-full px-3 py-2 text-xs rounded-lg border border-slate-300 focus:outline-none focus:border-blue-500"
            />
          </div>

          {/* 6-8. Quick Picks (Branch, Lead Source, Mode) */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label
                htmlFor="quick-lead-branch"
                className="block text-xs font-medium text-slate-600 mb-1"
              >
                Branch
              </label>
              <div className="relative">
                <MapPin className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <select
                  id="quick-lead-branch"
                  value={branch}
                  onChange={(e) => setBranch(e.target.value)}
                  className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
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
              <label
                htmlFor="quick-lead-source"
                className="block text-xs font-medium text-slate-600 mb-1"
              >
                Lead Source
              </label>
              <select
                id="quick-lead-source"
                value={leadSource}
                onChange={(e) => setLeadSource(e.target.value)}
                className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
              >
                {ALL_LEAD_SOURCES.map((src) => (
                  <option key={src} value={src}>
                    {src}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="quick-lead-mode"
                className="block text-xs font-medium text-slate-600 mb-1"
              >
                Mode
              </label>
              <select
                id="quick-lead-mode"
                value={transportMode}
                onChange={(e) => setTransportMode(e.target.value as TransportMode)}
                className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
              >
                {ALL_TRANSPORT_MODES.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* 9. Follow-up Date + Contacted Toggle + Coordinator Assign */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
            <div>
              <label
                htmlFor="quick-lead-followup"
                className="block text-xs font-medium text-slate-600 mb-1"
              >
                Next Follow-up Date
              </label>
              <div className="relative">
                <Calendar className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="quick-lead-followup"
                  type="date"
                  value={nextFollowupDate}
                  onChange={(e) => setNextFollowupDate(e.target.value)}
                  className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
                />
              </div>
              <div className="flex items-center gap-1.5 mt-1.5">
                {[
                  { label: 'Tomorrow', days: 1 },
                  { label: '+3 Days', days: 3 },
                  { label: '+1 Week', days: 7 },
                ].map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => handleQuickFollowup(preset.days)}
                    className="text-[11px] px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-600 cursor-pointer"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-col justify-between gap-2">
              <div>
                <label
                  htmlFor="quick-lead-status"
                  className="block text-xs font-medium text-slate-600 mb-1"
                >
                  Stage / Status
                </label>
                <select
                  id="quick-lead-status"
                  value={initialStatus}
                  onChange={(e) => setInitialStatus(e.target.value as TrackerStatus)}
                  className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
                >
                  <option value="Contacted">Contacted</option>
                  <option value="Quoted">Report Generated</option>
                  <option value="Report Sent">Report Sent</option>
                  <option value="Feedback Received">In Progress</option>
                  <option value="On Hold">On Hold / No Response</option>
                  <option value="Closed / Lost">Not Interested</option>
                  <option value="Assigned">Not Contacted (Assigned)</option>
                </select>
              </div>

              {isReportSent && (
                <div className="grid grid-cols-1 gap-2 p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                  <div>
                    <label
                      htmlFor="quick-lead-report-sent-to"
                      className="block text-[11px] font-semibold text-slate-700 mb-0.5"
                    >
                      Report sent to <span className="text-rose-500">*</span>
                    </label>
                    <input
                      id="quick-lead-report-sent-to"
                      type="text"
                      maxLength={255}
                      required={isReportSent}
                      value={reportSentTo}
                      onChange={(e) => setReportSentTo(e.target.value)}
                      placeholder="Recipient name or email"
                      className="w-full px-2.5 py-1 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="quick-lead-report-sent-branch"
                      className="block text-[11px] font-semibold text-slate-700 mb-0.5"
                    >
                      Report sent to branch <span className="text-rose-500">*</span>
                    </label>
                    <select
                      id="quick-lead-report-sent-branch"
                      required={isReportSent}
                      value={reportSentBranchSelect}
                      onChange={(e) => setReportSentBranchSelect(e.target.value)}
                      className="w-full px-2.5 py-1 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
                    >
                      <option value="">Select branch...</option>
                      {JET_FREIGHT_REPORT_BRANCHES.map((b) => (
                        <option key={b} value={b}>
                          {b}
                        </option>
                      ))}
                    </select>
                    {reportSentBranchSelect === 'Other' && (
                      <input
                        id="quick-lead-report-sent-branch-custom"
                        type="text"
                        maxLength={100}
                        required={isReportSent}
                        value={reportSentBranchCustom}
                        onChange={(e) => setReportSentBranchCustom(e.target.value)}
                        placeholder="Specify branch"
                        className="mt-1.5 w-full px-2.5 py-1 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
                      />
                    )}
                  </div>
                </div>
              )}

              {canAssignOthers && (
                <div>
                  <label
                    htmlFor="quick-lead-owner"
                    className="block text-[11px] font-medium text-slate-500 mb-0.5"
                  >
                    Assign Owner (Coordinator / Admin)
                  </label>
                  <select
                    id="quick-lead-owner"
                    value={assignedTo}
                    onChange={(e) => setAssignedTo(e.target.value)}
                    className="w-full px-2.5 py-1 text-xs rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-blue-500"
                  >
                    {assignableReps.map((rep) => (
                      <option key={rep.email || rep.name} value={rep.name}>
                        {rep.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
          </div>

          {/* Footer */}
          <div className="pt-3 border-t border-slate-200 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              disabled={isSaving}
              className="px-3.5 py-2 rounded-lg text-xs font-medium text-slate-700 bg-white hover:bg-slate-100 border border-slate-200 transition-colors cursor-pointer disabled:opacity-40"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 shadow-2xs transition-colors cursor-pointer disabled:opacity-50"
            >
              {isSaving ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Saving to AWS DB...</span>
                </>
              ) : (
                <>
                  <Plus className="w-3.5 h-3.5" />
                  <span>Save Lead</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
