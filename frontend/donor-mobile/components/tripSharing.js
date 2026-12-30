// Rules for sharing a donor's live location on the way to the hospital, and for keeping their saved
// location fresh. Kept free of React and native modules so they can be tested with `npm test`.
//
// Sharing is off until the donor turns it on for one trip. The server decides when it is over
// (arrived, request closed, three hours passed); the app only obeys. See backend/services/trip_sharing.py.

export const SHARE_EVERY_MS = 30000;
// The system can hand over positions faster than asked; never send more often than this.
export const MIN_GAP_MS = 15000;
// The saved location is refreshed when the app opens, but not on every glance at it.
export const REFRESH_GAP_MS = 10 * 60 * 1000;

const isLatitude = (v) => typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= 90;
const isLongitude = (v) => typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= 180;

/** The newest usable position in a batch from the system, as { lat, lng }, or null. */
export function newestPoint(locations) {
  for (let i = (locations || []).length - 1; i >= 0; i -= 1) {
    const { latitude, longitude } = locations[i]?.coords || {};
    if (isLatitude(latitude) && isLongitude(longitude)) return { lat: latitude, lng: longitude };
  }
  return null;
}

/** Whether enough time has passed. A clock set backwards never blocks sending. */
export const isDue = (last, now, gap) => !last || now < last || now - last >= gap;

/**
 * What to do after sending a position.
 * @param {{ data?: { sharing?: boolean, reason?: string }, status?: number }} answer status is 0 when the server was not reached
 * @returns {{ keep: boolean, reason: string|null }}
 */
export function afterSending({ data, status }) {
  if (data) return data.sharing ? { keep: true, reason: null } : { keep: false, reason: data.reason || 'ended' };
  // Signed out, or no longer matched to the request: nobody may receive this position.
  if (status === 401 || status === 403 || status === 404) return { keep: false, reason: 'ended' };
  return { keep: true, reason: null }; // no signal or a busy server: try again with the next position
}

/**
 * The trip to show: the server's list decides, so a yes given on the phone call appears too.
 * A trip the donor is on that the server no longer lists stays on screen marked `ended`, so they
 * are told instead of travelling for nothing. A trip they hid stays hidden.
 */
export function tripToShow({ trips, current, hiddenId }) {
  const list = trips || [];
  const same = current && list.find((trip) => trip.dispatch_id === current.dispatch_id);
  if (same) return { ...current, ...same, eta_minutes: current.eta_minutes ?? null, ended: false };
  const other = list.find((trip) => trip.dispatch_id !== hiddenId);
  if (other) return { ...other, ended: false };
  return current ? { ...current, sharing: false, ended: true } : null;
}

/** Text key for why sharing stopped by itself, or null when there is nothing to say. */
export function endedMessage(reason) {
  return { arrived: 'share.arrived', expired: 'share.expired', ended: 'share.ended', off: 'share.ended' }[reason] || null;
}
