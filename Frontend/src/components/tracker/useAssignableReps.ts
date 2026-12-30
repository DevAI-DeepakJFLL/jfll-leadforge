import { useEffect, useState } from 'react';
import { SalesRep, STANDARD_SALES_REPS } from '@/types/leadTracker';
import { fetchAssignableReps } from '@/services/leadTrackerService';

/**
 * Loads active role-assigned sales representatives from the API,
 * mapping each user to a known branch or 'Mumbai' fallback.
 */
export function useAssignableReps(enabled: boolean): SalesRep[] {
  const [reps, setReps] = useState<SalesRep[]>(() => [...STANDARD_SALES_REPS]);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    fetchAssignableReps()
      .then((list) => {
        if (!active || !Array.isArray(list) || list.length === 0) return;
        setReps(
          list.map((item) => {
            const known = STANDARD_SALES_REPS.find(
              (r) =>
                r.email.toLowerCase() === item.email.toLowerCase() ||
                r.name.toLowerCase() === item.name.toLowerCase()
            );
            return {
              name: item.name,
              email: item.email,
              branch: known?.branch || 'Mumbai Branch',
            };
          })
        );
      })
      .catch(() => {
        if (active) setReps([...STANDARD_SALES_REPS]);
      });
    return () => {
      active = false;
    };
  }, [enabled]);

  return reps;
}
