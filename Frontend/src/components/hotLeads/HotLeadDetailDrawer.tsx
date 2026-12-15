import React, { useState, useEffect, useRef } from 'react';
import {
  X,
  ExternalLink,
  Copy,
  Check,
  Building2,
  FileSpreadsheet,
  UserCheck,
  Phone,
  Mail,
  Linkedin,
  Ship,
  FileText,
  Search,
  CheckCircle2,
  MapPin,
  Pencil,
  PhoneCall,
  Plus,
  Loader2,
  Database,
  AlertCircle,
  ClipboardList,
} from 'lucide-react';
import { HotLead, HotLeadContactUpdatePayload } from '@/types/hotLeads';
import { formatInrCurrency, hasHotLeadContact, updateHotLeadContact } from '@/services/hotLeadsService';
import { getTrackedLeadByCompanyOrId } from '@/services/leadTrackerService';
import { AssignedBadge } from '@/components/ui/AssignedBadge';
import { SalesApproachTimeline, SalesStatusBadge } from '@/components/approach';
import {
  APPROACH_STATUS_CHANGED_EVENT,
  getCachedApproachStatus,
} from '@/services/approachLogService';
import { UserSession, isViewerUser } from '@/types/auth';
import { toSafeExternalUrl } from '@/types/apolloLead';
import { logger } from '@/utils/logger';

interface HotLeadDetailDrawerProps {
  isOpen: boolean;
  lead: HotLead | null;
  onClose: () => void;
  onNavigateToReport?: (companyName: string, id?: string, source?: string) => void;
  onFindInApollo?: (query: string) => void;
  onFindInDatamyne?: (query: string) => void;
  onLeadUpdated?: (lead: HotLead) => void;
  onLogApproach?: (lead: HotLead) => void;
  onAssignToTracker?: (lead: HotLead) => void;
  currentUser?: UserSession | null;
}

export const HotLeadDetailDrawer: React.FC<HotLeadDetailDrawerProps> = ({
  isOpen,
  lead,
  onClose,
  onNavigateToReport,
  onFindInApollo,
  onFindInDatamyne,
  onLeadUpdated,
  onLogApproach,
  onAssignToTracker,
  currentUser,
}) => {
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [, setApproachVersion] = useState<number>(0);
  const isViewer = isViewerUser(currentUser);
  const trackedLead = lead ? getTrackedLeadByCompanyOrId(lead.customerName, String(lead.srNo)) : undefined;

  useEffect(() => {
    const handleApproachUpdate = () => setApproachVersion((v) => v + 1);
    window.addEventListener(APPROACH_STATUS_CHANGED_EVENT, handleApproachUpdate);
    return () => window.removeEventListener(APPROACH_STATUS_CHANGED_EVENT, handleApproachUpdate);
  }, []);
  const previouslyFocusedElementRef = useRef<HTMLElement | null>(null);
  const copyTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Contact inline editing state for sales coordinators
  const [activeLead, setActiveLead] = useState<HotLead | null>(lead);
  const [isEditingContact, setIsEditingContact] = useState<boolean>(false);
  const [editPhone, setEditPhone] = useState<string>('');
  const [editPerson, setEditPerson] = useState<string>('');
  const [editEmail, setEditEmail] = useState<string>('');
  const [isSavingContact, setIsSavingContact] = useState<boolean>(false);
  const [saveSuccess, setSaveSuccess] = useState<boolean>(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    setActiveLead(lead);
    setIsEditingContact(false);
    setSaveSuccess(false);
    setSaveError(null);
    if (lead) {
      setEditPhone(lead.phone && lead.phone !== '-' ? lead.phone : '');
      setEditPerson(lead.contactPerson && lead.contactPerson !== '-' ? lead.contactPerson : '');
      setEditEmail(lead.email && lead.email !== '-' ? lead.email : '');
    }
  }, [lead]);

  const handleSaveContact = async () => {
    if (!activeLead || isSavingContact) return;
    setIsSavingContact(true);
    setSaveError(null);
    try {
      const payload: HotLeadContactUpdatePayload = {
        phone: editPhone.trim(),
        contactPerson: editPerson.trim(),
        email: editEmail.trim(),
      };
      await updateHotLeadContact(activeLead.srNo, payload);
      const updated: HotLead = {
        ...activeLead,
        phone: editPhone.trim(),
        contactPerson: editPerson.trim(),
        email: editEmail.trim(),
        isCustomContact: true,
      };
      setActiveLead(updated);
      setIsEditingContact(false);
      setSaveSuccess(true);
      onLeadUpdated?.(updated);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err: unknown) {
      const errorMessage = err instanceof Error ? err.message : 'Failed to save contact details. Please try again.';
      logger.error('HOT_LEADS', 'Failed to update contact', { error: String(err) });
      setSaveError(errorMessage);
    } finally {
      setIsSavingContact(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      if (typeof document !== 'undefined') {
        previouslyFocusedElementRef.current = document.activeElement as HTMLElement | null;
      }
    } else {
      if (previouslyFocusedElementRef.current) {
        previouslyFocusedElementRef.current.focus?.();
        previouslyFocusedElementRef.current = null;
      }
    }
  }, [isOpen]);

  useEffect(() => {
    return () => {
      if (copyTimeoutRef.current) {
        clearTimeout(copyTimeoutRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && isOpen) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !lead) return null;
  const currentLead = activeLead || lead;

  const handleCopy = (text: string, fieldId: string) => {
    if (!text || text === '-') return;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard) {
        navigator.clipboard.writeText(text);
      }
      setCopiedField(fieldId);
      if (copyTimeoutRef.current) clearTimeout(copyTimeoutRef.current);
      copyTimeoutRef.current = setTimeout(() => {
        setCopiedField(null);
      }, 2000);
    } catch {
      // Fallback
    }
  };

  const getCrmStatusBadge = (status: string) => {
    if (status === 'Active Customer' || status === 'JFLL Active') {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
          JFLL Active
        </span>
      );
    }
    if (status === 'Not Active Customer' || status === 'JFLL Inactive') {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200">
          <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />
          JFLL Inactive
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200">
        <span className="w-1.5 h-1.5 rounded-full bg-blue-500" />
        Fresh Data
      </span>
    );
  };

  return (
    <div className="fixed inset-0 z-50 overflow-hidden flex justify-end">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs transition-opacity duration-300 overscroll-contain"
        onClick={onClose}
        aria-hidden="true"
      />

      {/* Slide-over Panel */}
      <aside
        className="relative z-10 w-full max-w-full sm:max-w-lg bg-white border-l border-slate-200 shadow-2xl flex flex-col h-[100svh] max-h-[100svh] text-slate-900 overscroll-contain"
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawer-title"
      >
        {/* Header */}
        <div className="p-5 border-b border-slate-200 bg-slate-50/80 sticky top-0 z-20 flex items-start justify-between gap-4">
          <div className="space-y-1.5 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-mono font-semibold px-2 py-0.5 rounded bg-white text-slate-700 border border-slate-200 shadow-2xs">
                #{lead.srNo}
              </span>
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 shadow-2xs">
                <MapPin className="w-3 h-3 text-indigo-600" />
                <span>{lead.region || 'Delhi NCR'}</span>
              </span>
              {getCrmStatusBadge(lead.crmStatus)}
              <SalesStatusBadge
                status={getCachedApproachStatus('hot_leads', String(lead.srNo), lead.customerName)}
                size="sm"
              />
              {lead.salesRep && lead.salesRep !== '-' && (
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200 shadow-2xs">
                  <UserCheck className="w-3 h-3 text-blue-600" />
                  <span>Assigned: {lead.salesRep}</span>
                </span>
              )}
              {hasHotLeadContact(lead) ? (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 whitespace-nowrap shrink-0">
                  <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                  With Contacts
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-600 border border-slate-200 whitespace-nowrap shrink-0">
                  Without Contacts
                </span>
              )}
            </div>
            <h2 id="drawer-title" className="text-lg font-bold text-slate-900 tracking-tight leading-snug truncate">
              {lead.customerName}
            </h2>
            <div className="flex items-center gap-2 text-xs text-slate-500 font-mono">
              <span>GSTIN: {lead.gstin}</span>
              <button
                type="button"
                onClick={() => handleCopy(lead.gstin, 'gstin')}
                className="p-1 hover:text-slate-900 rounded hover:bg-slate-200/60 transition-colors"
                title="Copy GSTIN"
              >
                {copiedField === 'gstin' ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5 text-slate-400" />}
              </button>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 text-slate-400 hover:text-slate-700 rounded-lg hover:bg-slate-200/60 transition-colors shrink-0"
            aria-label="Close drawer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Scrollable Content Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {/* Card 1: Tax Turnover Audit */}
          <div className="p-4 rounded-xl bg-slate-50/70 border border-slate-200 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-slate-700 uppercase tracking-wider">
                <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
                <span>Audited Tax Invoice Turnover</span>
              </div>
              <span className="text-[11px] font-medium text-slate-500">GST Ledger</span>
            </div>
            <div className="flex items-baseline gap-3">
              <span className="text-2xl font-extrabold text-emerald-700 font-mono tracking-tight">
                {formatInrCurrency(lead.taxableTurnover)}
              </span>
              <span className="text-xs text-slate-500 font-mono">
                (₹{lead.taxableTurnover.toLocaleString('en-IN')})
              </span>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Verified operational freight billing extracted from client tax invoices. Cross-referenced against the internal CRM warehouse.
            </p>
          </div>

          {/* Card 2: Internal JFLL CRM Status & Sales Coordinator Contact Updates */}
          <div className="p-4 rounded-xl bg-slate-50/70 border border-slate-200 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-slate-700 uppercase tracking-wider">
                <Building2 className="w-4 h-4 text-blue-600" />
                <span>JFLL CRM Relationship</span>
              </div>
              <div className="flex items-center gap-2">
                {saveSuccess && (
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded border border-emerald-200 animate-fade-in">
                    <Check className="w-3 h-3" />
                    Saved to database
                  </span>
                )}
                {saveError && (
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-rose-700 bg-rose-50 px-2 py-0.5 rounded border border-rose-200 animate-fade-in" title={saveError}>
                    <AlertCircle className="w-3 h-3" />
                    Save failed
                  </span>
                )}
                {!isViewer && (
                  <button
                    type="button"
                    onClick={() => {
                      setIsEditingContact(!isEditingContact);
                      setSaveError(null);
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-semibold text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg transition-colors cursor-pointer"
                    title="Edit contact details (persists directly to database)"
                  >
                    <Pencil className="w-3 h-3" />
                    <span>{isEditingContact ? 'Cancel' : 'Edit Contacts'}</span>
                  </button>
                )}
              </div>
            </div>

            {isEditingContact ? (
              <div className="p-3.5 rounded-lg bg-white border border-blue-200 shadow-2xs space-y-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700 border-b border-slate-100 pb-2">
                  <Database className="w-3.5 h-3.5 text-blue-600" />
                  <span>Update Contact Details (Persisted to Database)</span>
                </div>
                {saveError && (
                  <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-start gap-2">
                    <AlertCircle className="w-4 h-4 shrink-0 text-rose-600 mt-0.5" />
                    <span className="leading-snug">{saveError}</span>
                  </div>
                )}
                <div className="space-y-2.5">
                  <div>
                    <label className="text-[11px] font-medium text-slate-600 block mb-1">
                      Contact Person Name
                    </label>
                    <input
                      type="text"
                      value={editPerson}
                      onChange={(e) => setEditPerson(e.target.value)}
                      placeholder="e.g. Rajesh Sharma"
                      className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white"
                      disabled={isSavingContact}
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-slate-600 block mb-1">
                      Direct Phone Number
                    </label>
                    <input
                      type="text"
                      value={editPhone}
                      onChange={(e) => setEditPhone(e.target.value)}
                      placeholder="e.g. +91 98765 43210"
                      className="w-full px-2.5 py-1.5 text-xs font-mono rounded-lg border border-slate-300 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white"
                      disabled={isSavingContact}
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-slate-600 block mb-1">
                      Direct Email Address
                    </label>
                    <input
                      type="email"
                      value={editEmail}
                      onChange={(e) => setEditEmail(e.target.value)}
                      placeholder="e.g. rajesh.sharma@company.com"
                      className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white"
                      disabled={isSavingContact}
                    />
                  </div>
                </div>
                <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
                  <button
                    type="button"
                    onClick={() => setIsEditingContact(false)}
                    disabled={isSavingContact}
                    className="px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-lg border border-slate-200 transition-colors cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={handleSaveContact}
                    disabled={isSavingContact}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors shadow-2xs cursor-pointer"
                  >
                    {isSavingContact ? (
                      <>
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        <span>Saving to DB...</span>
                      </>
                    ) : (
                      <>
                        <Check className="w-3.5 h-3.5" />
                        <span>Save to Database</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="p-3 rounded-lg bg-white border border-slate-200/90 shadow-2xs">
                    <span className="text-slate-500 block mb-1.5 text-[11px] font-medium">Assigned Sales Rep</span>
                    {(() => {
                      const tracked = getTrackedLeadByCompanyOrId(currentLead.customerName, currentLead.srNo);
                      const effectiveRep = (tracked && tracked.assigned_to) || (currentLead.salesRep && currentLead.salesRep !== '-' ? currentLead.salesRep : null);
                      return effectiveRep ? (
                        <AssignedBadge
                          assignedTo={effectiveRep}
                          branch={tracked?.branch}
                        />
                      ) : (
                        <span className="font-semibold text-slate-400 text-xs">None (Unassigned)</span>
                      );
                    })()}
                  </div>
                  <div className="p-3 rounded-lg bg-white border border-slate-200/90 shadow-2xs">
                    <span className="text-slate-500 block mb-1 text-[11px] font-medium">Internal Contact</span>
                    <span className="font-semibold text-slate-900 text-xs">
                      {currentLead.contactPerson && currentLead.contactPerson !== '-' ? currentLead.contactPerson : 'Not on file'}
                    </span>
                  </div>
                </div>

                <div className="pt-2 flex flex-wrap gap-2 text-xs border-t border-slate-200/60">
                  {currentLead.phone && currentLead.phone !== '-' ? (
                    <div className="flex items-center gap-1.5 text-slate-700 bg-white px-2.5 py-1 rounded-lg border border-slate-200 shadow-2xs">
                      <Phone className="w-3.5 h-3.5 text-slate-500" />
                      <span>{currentLead.phone}</span>
                      <button
                        type="button"
                        onClick={() => handleCopy(currentLead.phone, 'phone')}
                        className="p-0.5 hover:text-slate-900 rounded hover:bg-slate-100"
                        title="Copy Phone"
                      >
                        {copiedField === 'phone' ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3 text-slate-400" />}
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setIsEditingContact(true)}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 px-2.5 py-1 rounded-lg transition-colors cursor-pointer"
                    >
                      <Plus className="w-3 h-3" />
                      <span>Add Phone Number</span>
                    </button>
                  )}

                  {currentLead.email && currentLead.email !== '-' ? (
                    <div className="flex items-center gap-1.5 text-slate-700 bg-white px-2.5 py-1 rounded-lg border border-slate-200 shadow-2xs">
                      <Mail className="w-3.5 h-3.5 text-slate-500" />
                      <span className="font-mono">{currentLead.email}</span>
                      <button
                        type="button"
                        onClick={() => handleCopy(currentLead.email, 'email')}
                        className="p-0.5 hover:text-slate-900 rounded hover:bg-slate-100"
                        title="Copy Email"
                      >
                        {copiedField === 'email' ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3 text-slate-400" />}
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setIsEditingContact(true)}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 px-2.5 py-1 rounded-lg transition-colors cursor-pointer"
                    >
                      <Plus className="w-3 h-3" />
                      <span>Add Email Address</span>
                    </button>
                  )}

                  {currentLead.isCustomContact && (
                    <span className="inline-flex items-center gap-1 text-[10px] font-medium text-blue-700 bg-blue-50 px-2 py-0.5 rounded border border-blue-200">
                      <Database className="w-3 h-3" />
                      Database Persisted
                    </span>
                  )}
                </div>
              </>
            )}
          </div>

          {/* Card 3: Apollo Decision Maker Profile */}
          <div className="p-4 rounded-xl bg-slate-50/70 border border-slate-200 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-slate-700 uppercase tracking-wider">
                <UserCheck className="w-4 h-4 text-purple-600" />
                <span>Apollo Freight Intelligence</span>
              </div>
              {lead.apolloDomain !== '-' && (
                <span className="text-xs text-purple-700 font-mono font-medium">
                  {lead.apolloDomain}
                </span>
              )}
            </div>

            {lead.apolloDecisionMaker && lead.apolloDecisionMaker !== '-' ? (
              <div className="p-3.5 rounded-lg bg-white border border-purple-200/80 shadow-2xs space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                      {lead.apolloDecisionMaker}
                      {lead.emailStatus === 'Verified' && (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                          Verified Email
                        </span>
                      )}
                      {lead.emailStatus === 'Extrapolated' && (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                          Extrapolated
                        </span>
                      )}
                    </h3>
                    <p className="text-xs text-slate-600 mt-0.5">{lead.decisionMakerTitle}</p>
                    <p className="text-[11px] text-slate-500 mt-1">
                      {lead.apolloMatchedEntity !== '-' ? lead.apolloMatchedEntity : lead.customerName}
                      {lead.apolloEmployees !== '-' && ` • ${lead.apolloEmployees}`}
                    </p>
                  </div>

                  {(() => {
                    const safeLinkedin = toSafeExternalUrl(lead.linkedinProfile);
                    return safeLinkedin ? (
                      <a
                        href={safeLinkedin}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold bg-blue-50 hover:bg-blue-100 text-blue-700 border border-blue-200 transition-colors shrink-0 shadow-2xs"
                      >
                        <Linkedin className="w-3.5 h-3.5 fill-current" />
                        <span>LinkedIn</span>
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    ) : null;
                  })()}
                </div>

                {lead.decisionMakerEmail && lead.decisionMakerEmail !== '-' && (
                  <div className="flex items-center justify-between p-2 rounded-lg bg-slate-50 border border-slate-200 text-xs">
                    <div className="flex items-center gap-2">
                      <Mail className="w-3.5 h-3.5 text-purple-600" />
                      <span className="font-mono text-slate-700">{lead.decisionMakerEmail}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleCopy(lead.decisionMakerEmail, 'dmEmail')}
                      className={`px-2 py-1 rounded text-xs font-medium flex items-center gap-1 transition-all ${
                        copiedField === 'dmEmail'
                          ? 'bg-emerald-50 text-emerald-700 border border-emerald-300'
                          : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-100 shadow-2xs'
                      }`}
                    >
                      {copiedField === 'dmEmail' ? (
                        <>
                          <Check className="w-3 h-3 text-emerald-600" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3 h-3 text-slate-500" />
                          <span>Copy</span>
                        </>
                      )}
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div className="p-3.5 rounded-lg bg-white border border-slate-200 text-xs text-slate-500 flex items-center justify-between shadow-2xs">
                <span>No direct executive contact found in Apollo starter sample.</span>
                <button
                  type="button"
                  onClick={() => onFindInApollo?.(lead.customerName)}
                  className="text-xs text-purple-700 hover:text-purple-800 font-semibold underline"
                >
                  Search 15.5M Contacts →
                </button>
              </div>
            )}
          </div>

          {/* Card 4: Datamyne Customs Activity */}
          <div className="p-4 rounded-xl bg-slate-50/70 border border-slate-200 space-y-2">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-slate-700 uppercase tracking-wider">
                <Ship className="w-4 h-4 text-blue-600" />
                <span>Datamyne International Trade Activity</span>
              </div>
              <span className="text-[11px] text-slate-500">Customs Shipments</span>
            </div>

            {lead.datamyneTradeActivity && lead.datamyneTradeActivity !== '-' ? (
              <div className="p-3 rounded-lg bg-blue-50/60 border border-blue-200/80 text-xs text-blue-900 shadow-2xs">
                <span className="font-semibold block text-blue-800 mb-1">Recorded Foreign Trade Volume:</span>
                <p className="leading-relaxed">{lead.datamyneTradeActivity}</p>
              </div>
            ) : (
              <p className="text-xs text-slate-500">
                No international customs shipment records cross-matched in the current Datamyne snapshot.
              </p>
            )}
          </div>

          {/* Card 5: Sales Outreach Log & Timeline */}
          <SalesApproachTimeline
            entityType="hot_leads"
            entityId={String(lead.srNo)}
            companyName={lead.customerName}
            onOpenLogModal={() => {
              if (!isViewer) {
                onLogApproach?.(lead);
              }
            }}
            showConvertButton={false}
          />
        </div>

        {/* Screen Reader Live Status Region */}
        <span role="status" aria-live="polite" className="sr-only">
          {copiedField ? `${copiedField} copied to clipboard` : ''}
        </span>

        {/* Sticky Footer Actions */}
        <div className="p-4 border-t border-slate-200 bg-white sticky bottom-0 z-20 flex flex-wrap items-center justify-between gap-2.5 shadow-xs">
          {!isViewer && onLogApproach && (
            <button
              type="button"
              onClick={() => onLogApproach(lead)}
              className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2.5 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-700 text-white transition-colors shadow-2xs"
            >
              <PhoneCall className="w-3.5 h-3.5" />
              <span>Log Sales Activity</span>
            </button>
          )}

          {trackedLead ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-2.5 bg-blue-50 border border-blue-200 text-blue-800 rounded-lg text-xs font-semibold shadow-2xs">
              <UserCheck className="w-3.5 h-3.5 text-blue-600" />
              <span>Assigned to {trackedLead.assigned_to}</span>
            </div>
          ) : (
            !isViewer &&
            onAssignToTracker && (
              <button
                type="button"
                onClick={() => onAssignToTracker(lead)}
                className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2.5 rounded-lg text-xs font-bold bg-amber-500 hover:bg-amber-600 text-white transition-colors shadow-2xs cursor-pointer"
              >
                <ClipboardList className="w-3.5 h-3.5" />
                <span>Assign &amp; Track</span>
              </button>
            )
          )}
          <button
            type="button"
            onClick={() => onNavigateToReport?.(lead.customerName, String(lead.srNo), 'hot_leads')}
            className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-lg text-xs font-bold bg-emerald-600 hover:bg-emerald-700 text-white transition-colors shadow-2xs whitespace-nowrap shrink-0 cursor-pointer"
          >
            <FileText className="w-4 h-4 shrink-0" />
            <span>Generate Client Report</span>
          </button>

          <button
            type="button"
            onClick={() => onFindInApollo?.(lead.apolloDecisionMaker && lead.apolloDecisionMaker !== '-' ? lead.apolloDecisionMaker : lead.customerName)}
            className="inline-flex items-center justify-center gap-1.5 px-3 py-2.5 rounded-lg text-xs font-semibold bg-purple-50 hover:bg-purple-100 text-purple-700 border border-purple-200 transition-colors shadow-2xs"
          >
            <Search className="w-3.5 h-3.5" />
            <span>Find in Apollo</span>
          </button>

          {lead.datamyneTradeActivity !== '-' && (
            <button
              type="button"
              onClick={() => onFindInDatamyne?.(lead.customerName)}
              className="inline-flex items-center justify-center gap-1.5 px-3 py-2.5 rounded-lg text-xs font-semibold bg-blue-50 hover:bg-blue-100 text-blue-700 border border-blue-200 transition-colors shadow-2xs"
            >
              <Ship className="w-3.5 h-3.5" />
              <span>DataMyne Trade</span>
            </button>
          )}
        </div>
      </aside>
    </div>
  );
};
