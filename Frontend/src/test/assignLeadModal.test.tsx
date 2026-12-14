import React from 'react';
import { renderToString } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AssignLeadModal } from '@/components/tracker/AssignLeadModal';
import * as leadTrackerService from '@/services/leadTrackerService';
import type { UserSession } from '@/types/auth';

const ADMIN_SESSION: UserSession = {
  token: 'tok-admin',
  email: 'deepak@jfll.com',
  name: 'Deepak',
  role: 'Root Admin',
};

const REP_SESSION: UserSession = {
  token: 'tok-rep',
  email: 'snehal.birje@jfll.com',
  name: 'Snehal Birje',
  role: 'Sales Representative',
};

function findElements(
  node: React.ReactNode,
  predicate: (el: React.ReactElement<any>) => boolean,
  acc: React.ReactElement<any>[] = []
): React.ReactElement<any>[] {
  if (!node || typeof node === 'boolean' || typeof node === 'string' || typeof node === 'number') {
    return acc;
  }
  if (Array.isArray(node)) {
    node.forEach((child) => findElements(child, predicate, acc));
    return acc;
  }
  if (React.isValidElement<any>(node)) {
    if (predicate(node)) acc.push(node);
    if (node.props?.children) findElements(node.props.children, predicate, acc);
  }
  return acc;
}

function renderWithHooks<P>(Component: React.FC<P>, initialProps: P) {
  const hooks: any[] = [];
  let hookIndex = 0;
  let pendingEffects: Array<{ idx: number; effect: () => (() => void) | void }> = [];
  let cleanups: Array<(() => void) | void> = [];
  let currentProps = initialProps;
  let lastTree: React.ReactNode = null;
  let isRendering = false;
  let needsRerender = false;

  const dispatcher: any = {
    useState<S>(initialState: S | (() => S)) {
      const idx = hookIndex++;
      if (hooks[idx] === undefined) {
        hooks[idx] = typeof initialState === 'function' ? (initialState as () => S)() : initialState;
      }
      const setState = (action: S | ((prev: S) => S)) => {
        const next = typeof action === 'function' ? (action as (prev: S) => S)(hooks[idx]) : action;
        if (!Object.is(next, hooks[idx])) {
          hooks[idx] = next;
          if (isRendering) needsRerender = true;
          else render(currentProps);
        }
      };
      return [hooks[idx], setState];
    },
    useEffect(effect: () => (() => void) | void, deps?: readonly any[]) {
      const idx = hookIndex++;
      const prev = hooks[idx];
      const changed = !prev || !deps || !deps.every((d, i) => Object.is(d, prev.deps[i]));
      if (changed) {
        hooks[idx] = { deps };
        pendingEffects.push({ idx, effect });
      }
    },
    useRef<T>(initialValue: T) {
      const idx = hookIndex++;
      if (hooks[idx] === undefined) hooks[idx] = { current: initialValue };
      return hooks[idx];
    },
    useCallback<T>(fn: T) {
      return fn;
    },
    useMemo<T>(fn: () => T) {
      return fn();
    },
  };

  const reactInternals = (React as any).__SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED;
  const dispatcherContainer = reactInternals.ReactCurrentDispatcher;
  const key = 'current';

  function render(props: P) {
    currentProps = props;
    const prevDispatcher = dispatcherContainer[key];
    dispatcherContainer[key] = dispatcher;
    try {
      let guard = 0;
      do {
        needsRerender = false;
        isRendering = true;
        hookIndex = 0;
        pendingEffects = [];
        lastTree = Component(currentProps);
        isRendering = false;
        guard++;
      } while (needsRerender && guard < 10);
    } finally {
      dispatcherContainer[key] = prevDispatcher;
    }
    const effects = pendingEffects.splice(0);
    effects.forEach(({ idx, effect }) => {
      if (cleanups[idx]) cleanups[idx]!();
      cleanups[idx] = effect();
    });
    return lastTree;
  }

  return {
    render,
    getTree: () => lastTree,
    unmount: () => cleanups.forEach((c) => c?.()),
  };
}

describe('AssignLeadModal', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(leadTrackerService, 'fetchAssignableReps').mockResolvedValue([
      { name: 'Snehal Birje', email: 'snehal.birje@jfll.com', role: 'Sales Representative' },
      { name: 'Akash Dhara', email: 'akash.dhara@jfll.com', role: 'Commercial' },
    ]);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders Admin assignee selector and read-only self-assignment for standard reps', () => {
    const adminHtml = renderToString(
      <AssignLeadModal
        isOpen={true}
        onClose={() => {}}
        currentUser={ADMIN_SESSION}
        initialData={{ company_name: 'Oceanic Exports Pvt Ltd', linked_entity_type: 'datamyne' }}
      />
    );
    expect(adminHtml).toContain('Assign Lead to User');
    expect(adminHtml).toContain('Oceanic Exports Pvt Ltd');
    expect(adminHtml).toContain('<select');
    expect(adminHtml).toContain('Snehal Birje');
    expect(adminHtml).toContain('Akash Dhara');

    const repHtml = renderToString(
      <AssignLeadModal
        isOpen={true}
        onClose={() => {}}
        currentUser={REP_SESSION}
        initialData={{ company_name: 'Oceanic Exports Pvt Ltd', linked_entity_type: 'datamyne' }}
      />
    );
    expect(repHtml).toContain('value="Snehal Birje"');
    expect(repHtml).toContain('readonly=""');
  });

  it('fetches assignable reps and submits createTrackedLead with assigned_to_email & assigned_by', async () => {
    const createSpy = vi.spyOn(leadTrackerService, 'createTrackedLead').mockResolvedValue({
      id: 'trk_new_1',
      company_name: 'Oceanic Exports Pvt Ltd',
      assigned_to: 'Akash Dhara',
      assigned_to_email: 'akash.dhara@jfll.com',
      assigned_by: 'Deepak',
      branch: 'Gujarat',
      status: 'Assigned',
      transport_mode: 'Sea Freight (FCL)',
      routing_type: 'Freehand',
      linked_entity_type: 'datamyne',
      linked_entity_id: 'dm_101',
      history: [],
      created_at: '2026-12-14T10:00:00Z',
      updated_at: '2026-12-14T10:00:00Z',
    } as any);

    const onAssigned = vi.fn();
    const onClose = vi.fn();
    const harness = renderWithHooks(AssignLeadModal, {
      isOpen: true,
      onClose,
      onAssigned,
      currentUser: ADMIN_SESSION,
      initialData: {
        company_name: 'Oceanic Exports Pvt Ltd',
        linked_entity_type: 'datamyne',
        linked_entity_id: 'dm_101',
        lead_source: 'DataMyne Trade',
        transport_mode: 'Air Freight',
        routing_type: 'Freehand',
        contact_person: 'Ravi Mehta',
        contact_email: 'ravi@oceanic.com',
      },
    });

    harness.render({
      isOpen: true,
      onClose,
      onAssigned,
      currentUser: ADMIN_SESSION,
      initialData: {
        company_name: 'Oceanic Exports Pvt Ltd',
        linked_entity_type: 'datamyne',
        linked_entity_id: 'dm_101',
        lead_source: 'DataMyne Trade',
        transport_mode: 'Air Freight',
        routing_type: 'Freehand',
        contact_person: 'Ravi Mehta',
        contact_email: 'ravi@oceanic.com',
      },
    });

    await Promise.resolve();
    await Promise.resolve();

    const selectEl = findElements(harness.getTree(), (el) => el.type === 'select' && el.props.id === 'assign-user-select')[0];
    expect(selectEl).toBeTruthy();
    selectEl.props.onChange({ target: { value: 'Akash Dhara' } });

    const notesEl = findElements(harness.getTree(), (el) => el.type === 'textarea' && el.props.id === 'assign-notes-input')[0];
    notesEl.props.onChange({ target: { value: 'Priority Gujarat FCL lane' } });

    const formEl = findElements(harness.getTree(), (el) => el.type === 'form')[0];
    await formEl.props.onSubmit({ preventDefault: () => {} });

    expect(createSpy).toHaveBeenCalledTimes(1);
    const payload = createSpy.mock.calls[0][0];
    expect(payload.company_name).toBe('Oceanic Exports Pvt Ltd');
    expect(payload.assigned_to).toBe('Akash Dhara');
    expect(payload.assigned_to_email).toBe('akash.dhara@jfll.com');
    expect(payload.assigned_by).toBe('Deepak');
    expect(payload.branch).toBe('Mumbai');
    expect(payload.linked_entity_type).toBe('datamyne');
    expect(payload.linked_entity_id).toBe('dm_101');
    expect(payload.feedback_notes).toBe('Priority Gujarat FCL lane');
    expect(onAssigned).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
    harness.unmount();
  });

  it('does not leak admin initialData.assigned_to_email when fetchAssignableReps fails and assignee differs', async () => {
    vi.spyOn(leadTrackerService, 'fetchAssignableReps').mockRejectedValue(new Error('Network error'));
    const createSpy = vi.spyOn(leadTrackerService, 'createTrackedLead').mockResolvedValue({
      id: 'trk_new_2',
      company_name: 'Fallback Freight Co',
      assigned_to: 'Unlisted Rep',
      assigned_to_email: null,
      assigned_by: 'Deepak',
      branch: 'Mumbai',
      status: 'Assigned',
      transport_mode: 'Air Freight',
      routing_type: 'Freehand',
      history: [],
      created_at: '2026-12-14T10:00:00Z',
      updated_at: '2026-12-14T10:00:00Z',
    } as any);

    const harness = renderWithHooks(AssignLeadModal, {
      isOpen: true,
      onClose: () => {},
      currentUser: ADMIN_SESSION,
      initialData: {
        company_name: 'Fallback Freight Co',
        assigned_to: 'Deepak',
        assigned_to_email: 'deepak@jfll.com',
      },
    });
    harness.render({
      isOpen: true,
      onClose: () => {},
      currentUser: ADMIN_SESSION,
      initialData: {
        company_name: 'Fallback Freight Co',
        assigned_to: 'Deepak',
        assigned_to_email: 'deepak@jfll.com',
      },
    });

    await Promise.resolve();
    await Promise.resolve();

    const selectEl = findElements(harness.getTree(), (el) => el.type === 'select' && el.props.id === 'assign-user-select')[0];
    selectEl.props.onChange({ target: { value: 'Unlisted Rep' } });

    const formEl = findElements(harness.getTree(), (el) => el.type === 'form')[0];
    await formEl.props.onSubmit({ preventDefault: () => {} });

    expect(createSpy).toHaveBeenCalledTimes(1);
    const payload = createSpy.mock.calls[0][0];
    expect(payload.assigned_to).toBe('Unlisted Rep');
    expect(payload.assigned_to_email).toBeNull();
    harness.unmount();
  });
});
