import { useCallback, useState } from 'react';
import { UserSession } from '@/types/auth';
import { ApolloLead } from '@/types/apolloLead';
import { DatamyneLead } from '@/types/datamyneLead';
import { HotLead } from '@/types/hotLeads';
import { LeadTrackerCreatePayload, STANDARD_SALES_REPS } from '@/types/leadTracker';
import { extractFirstDirectorName } from '@/utils/apolloUtils';

function resolveUserBranch(userName: string, userEmail: string): string {
  const matchedRep = STANDARD_SALES_REPS.find(
    (r) =>
      (userName && r.name.toLowerCase() === userName.toLowerCase()) ||
      (userEmail && r.email.toLowerCase() === userEmail.toLowerCase())
  );
  if (!matchedRep) return 'Mumbai';
  return matchedRep.branch === 'Delhi' ? 'Delhi NCR' : matchedRep.branch;
}

export function buildTrackerAssignPayload(
  lead: DatamyneLead | ApolloLead,
  currentUser?: UserSession | null
): LeadTrackerCreatePayload {
  const isApollo = 'organization_name' in lead;
  const companyName = isApollo ? lead.organization_name : lead.company_name;
  const phone = lead.phone || null;
  const email = !isApollo && (lead as DatamyneLead).email ? (lead as DatamyneLead).email : null;
  const entityId = isApollo
    ? (lead as ApolloLead).organization_id || null
    : (lead as DatamyneLead).id
    ? String((lead as DatamyneLead).id)
    : null;

  const userName = currentUser?.name?.trim() || '';
  const userEmail = currentUser?.email?.trim() || '';
  const assignee = userName || userEmail || 'Sales Coordinator';

  return {
    company_name: companyName,
    assigned_to: assignee,
    assigned_to_email: userEmail || null,
    branch: resolveUserBranch(userName, userEmail),
    contact_person:
      !isApollo && (lead as DatamyneLead).directors
        ? extractFirstDirectorName((lead as DatamyneLead).directors)
        : null,
    contact_phone: phone,
    contact_email: email,
    status: 'Assigned',
    transport_mode:
      !isApollo && (lead as DatamyneLead).transport_mode === 'Ocean'
        ? 'Ocean FCL'
        : 'Air Freight',
    routing_type: 'Not Specified',
    assigned_by: userName || userEmail || '',
    linked_entity_type: isApollo ? 'apollo' : 'datamyne',
    linked_entity_id: entityId,
    country: isApollo
      ? (lead as ApolloLead).hq_country || null
      : (lead as DatamyneLead).country || null,
    feedback_notes: `Assigned from ${isApollo ? 'Apollo database' : 'DataMyne intelligence'}.`,
  };
}

export function buildHotLeadAssignPayload(
  lead: HotLead,
  currentUser?: UserSession | null
): LeadTrackerCreatePayload {
  return {
    company_name: lead.customerName,
    assigned_to: currentUser?.name || STANDARD_SALES_REPS[0]?.name || 'Snehal Birje',
    assigned_by: currentUser?.name || 'Admin',
    branch: lead.region === 'Mumbai' ? 'Mumbai' : lead.region || 'Mumbai',
    status: 'Assigned',
    transport_mode: 'Air Freight',
    routing_type: 'Freehand',
    contact_person: lead.apolloDecisionMaker !== '-' ? lead.apolloDecisionMaker : undefined,
    contact_phone: lead.phone !== '-' ? lead.phone : undefined,
    contact_email: lead.email !== '-' ? lead.email : undefined,
    linked_entity_type: 'hot_leads',
    linked_entity_id: String(lead.srNo),
    country: 'India',
    lead_source: 'Hot Leads',
  };
}

export function useLeadAssignment(currentUser?: UserSession | null) {
  const [assignTargetPayload, setAssignTargetPayload] = useState<
    (Partial<LeadTrackerCreatePayload> & { company_name: string }) | null
  >(null);

  const handleAssignToTracker = useCallback(
    (lead: DatamyneLead | ApolloLead) => {
      setAssignTargetPayload(buildTrackerAssignPayload(lead, currentUser));
    },
    [currentUser]
  );

  const handleAssignHotLeadToTracker = useCallback(
    (lead: HotLead) => {
      setAssignTargetPayload(buildHotLeadAssignPayload(lead, currentUser));
    },
    [currentUser]
  );

  return {
    assignTargetPayload,
    setAssignTargetPayload,
    handleAssignToTracker,
    handleAssignHotLeadToTracker,
  };
}
