// Pure rules for the donor map, kept free of React and Leaflet so they can be tested with `npm test`.
//
// The server decides what a hospital may see: `nearby` donors are unnamed and placed within about
// 1 km, `matched` donors have a name, and only a donor who is sharing their trip has an exact
// position (`live_at` is set). Nothing here can make a position more precise.

export const ALL_GROUPS = 'all';

// Groups a request calls, as in backend/services/blood_groups.py.
export function requestGroups(selection) {
  if (selection === 'All positive') return ['A+', 'B+', 'AB+', 'O+'];
  if (selection === 'All negative') return ['A-', 'B-', 'AB-', 'O-'];
  return selection ? [selection] : [];
}

const YES = new Set(['accepted', 'en_route', 'completed']);

/**
 * The request's donors as the map shows them now: the last map answer, with the call status and
 * live position that have arrived on the live feed since.
 */
export function mergeMatched(rows, liveDonors) {
  return (rows || []).map((row) => {
    const now = liveDonors?.[row.donor_id];
    if (!now) return row;
    // Whether they can be called follows from the status, so wait for the server's word on a new one.
    const call = now.status === row.status ? {} : { can_call: false, call_note: 'Updating this donor…' };
    const next = { ...row, ...call, status: now.status, eta_minutes: now.eta ?? row.eta_minutes, arrived: Boolean(now.arrived) };
    if (now.live && YES.has(now.status)) {
      return { ...next, lat: now.live.lat, lng: now.live.lng, live_at: now.live.at, distance_km: now.distance };
    }
    return next;
  });
}

/** Changes whenever the server has something new to say about the request's donors. */
export function matchedSignature(liveDonors) {
  return Object.values(liveDonors || {})
    .map((d) => `${d.id}:${d.status}:${d.live ? 1 : 0}:${d.arrived ? 1 : 0}`)
    .sort()
    .join('|');
}

/** Dots to draw for the chosen filter: every group, one group, or the groups a request calls. */
export function filterDots(dots, groups) {
  if (!groups || groups === ALL_GROUPS) return dots || [];
  const wanted = new Set(Array.isArray(groups) ? groups : [groups]);
  return (dots || []).filter((d) => wanted.has(d.blood_group));
}

/** For each blood group: how many nearby donors can be called now, and how many there are in all. */
export function countByGroup(dots, order) {
  const counts = Object.fromEntries(order.map((g) => [g, { group: g, ready: 0, total: 0 }]));
  (dots || []).forEach((d) => {
    const row = counts[d.blood_group];
    if (!row) return; // rare groups typed in by hand
    row.total += 1;
    if (d.state === 'ready') row.ready += 1;
  });
  return order.map((g) => counts[g]);
}

/** Closest first; donors who can be called now before those who cannot. */
export function sortDots(dots) {
  return [...dots].sort((a, b) => (b.state === 'ready') - (a.state === 'ready') || a.distance_km - b.distance_km);
}

export function formatDay(isoDate) {
  if (!isoDate) return '';
  const [y, m, d] = isoDate.slice(0, 10).split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });
}

/** Eligibility in words. */
export function eligibility(donor) {
  if (donor.state === 'ready') return { label: 'Can donate now', tone: 'green' };
  if (donor.state === 'recovering') return { label: `Can donate again on ${formatDay(donor.available_from)}`, tone: 'amber' };
  return { label: 'Not taking calls', tone: 'muted' };
}

/** Whether staff can call this unnamed donor for the request on screen, and if not, why. */
export function dotCall(dot, request) {
  if (!request || request.closed) return { allowed: false, note: 'Raise a request first. Donors are only called for an open request.' };
  if (dot.state === 'recovering') return { allowed: false, note: `This donor is recovering until ${formatDay(dot.available_from)}.` };
  if (dot.state !== 'ready') return { allowed: false, note: 'This donor is not taking calls at the moment.' };
  if (!requestGroups(request.bloodGroup).includes(dot.blood_group)) {
    return { allowed: false, note: `This request is for ${request.bloodGroup.replace('-', '−')} donors.` };
  }
  return { allowed: true, note: null };
}

/** How a matched donor is drawn. `en route` without `live` means they said yes but do not share their position. */
export function pinLook(donor) {
  if (donor.arrived) return { tone: 'green', word: 'Arrived', live: false, pulse: false };
  if (YES.has(donor.status)) {
    return donor.live_at
      ? { tone: 'green', word: donor.eta_minutes != null ? `${donor.eta_minutes} min away` : 'On the way', live: true, pulse: true }
      : { tone: 'green', word: 'Said yes', live: false, pulse: false };
  }
  if (donor.status === 'donated') return { tone: 'green', word: 'Donated', live: false, pulse: false };
  if (donor.status === 'ringing' || donor.status === 'answered') return { tone: 'blue', word: 'Calling', live: false, pulse: true };
  return { tone: 'muted', word: donor.status === 'declined' ? 'Said no' : 'No answer', live: false, pulse: false };
}

export const initials = (name) => (name || '?').trim().split(/\s+/).map((w) => w[0]).join('').slice(0, 2).toUpperCase();
