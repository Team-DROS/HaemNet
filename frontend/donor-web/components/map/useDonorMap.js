// Loads what the map shows. It runs only while the map tab is open: once when it opens, once a
// minute after that while the browser tab is visible, and soon after a donor's status changes.
// Movement of donors on their way arrives on the live feed and needs no request.

import { useCallback, useEffect, useRef, useState } from 'react';
import { matchedSignature } from './mapData';

const REFRESH_MS = 60000;
const SETTLE_MS = 3000; // calls go out in bursts; wait for a burst to finish

export function useDonorMap(loadMap, request) {
  const [state, setState] = useState({ data: null, error: null });
  const requestId = request?.id || null;
  const latest = useRef(0);

  const refresh = useCallback(async () => {
    latest.current += 1;
    const turn = latest.current;
    try {
      const data = await loadMap(requestId);
      if (turn === latest.current) setState({ data: { ...data, requestId }, error: null });
    } catch (e) {
      if (turn === latest.current) setState((s) => ({ ...s, error: e.message }));
    }
  }, [loadMap, requestId]);

  useEffect(() => {
    refresh();
    const visible = () => typeof document === 'undefined' || document.visibilityState === 'visible';
    const timer = setInterval(() => { if (visible()) refresh(); }, REFRESH_MS);
    return () => { clearInterval(timer); latest.current += 1; };
  }, [refresh]);

  const signature = matchedSignature(request?.donors);
  const seen = useRef(signature);
  useEffect(() => {
    if (seen.current === signature) return undefined;
    const timer = setTimeout(() => { seen.current = signature; refresh(); }, SETTLE_MS);
    return () => clearTimeout(timer);
  }, [signature, refresh]);

  return { ...state, refresh };
}
