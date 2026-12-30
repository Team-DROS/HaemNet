import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  ALL_GROUPS, countByGroup, dotCall, eligibility, filterDots, initials, matchedSignature, mergeMatched, pinLook, requestGroups, sortDots,
} from '../components/map/mapData.js';

const dot = (extra) => ({ ref: 'r', blood_group: 'O-', state: 'ready', distance_km: 2, available_from: null, ...extra });
const row = (extra) => ({ donor_id: 'd1', name: 'Asha Rao', status: 'en_route', lat: 13, lng: 80, live_at: null, eta_minutes: 20, can_call: false, call_note: 'said yes', ...extra });
const request = { id: 'dp-1', bloodGroup: 'O-', closed: false };

test('a request calls its own group, or four for the broad choices', () => {
  assert.deepEqual(requestGroups('O-'), ['O-']);
  assert.deepEqual(requestGroups('All positive').length, 4);
  assert.deepEqual(requestGroups(''), []);
});

test('the filter shows one group, several, or everyone', () => {
  const dots = [dot(), dot({ blood_group: 'A+' }), dot({ blood_group: 'Bombay (hh)' })];
  assert.equal(filterDots(dots, ALL_GROUPS).length, 3);
  assert.equal(filterDots(dots, 'A+').length, 1);
  assert.equal(filterDots(dots, ['A+', 'O-']).length, 2);
  assert.deepEqual(filterDots(undefined, 'A+'), []);
});

test('counts by group ignore groups that are not listed', () => {
  const dots = [dot(), dot({ state: 'recovering' }), dot({ blood_group: 'Bombay (hh)' })];
  assert.deepEqual(countByGroup(dots, ['O-', 'A+']), [{ group: 'O-', ready: 1, total: 2 }, { group: 'A+', ready: 0, total: 0 }]);
});

test('donors who can be called come first, closest first', () => {
  const dots = [dot({ ref: 'a', distance_km: 5 }), dot({ ref: 'b', state: 'recovering', distance_km: 1 }), dot({ ref: 'c' })];
  assert.deepEqual(sortDots(dots).map((d) => d.ref), ['c', 'a', 'b']);
});

test('eligibility is said in words, with the date', () => {
  assert.equal(eligibility(dot()).label, 'Can donate now');
  assert.match(eligibility(dot({ state: 'recovering', available_from: '2027-01-14' })).label, /14 January 2027/);
  assert.equal(eligibility(dot({ state: 'unavailable' })).label, 'Not taking calls');
});

test('an unnamed donor can be called only for an open request of their group', () => {
  assert.equal(dotCall(dot(), request).allowed, true);
  assert.equal(dotCall(dot(), null).allowed, false);
  assert.equal(dotCall(dot(), { ...request, closed: true }).allowed, false);
  assert.match(dotCall(dot({ blood_group: 'A+' }), request).note, /O− donors/);
  assert.match(dotCall(dot({ state: 'recovering', available_from: '2027-01-14' }), request).note, /14 January/);
  assert.equal(dotCall(dot({ state: 'unavailable' }), request).allowed, false);
});

test('live news replaces the last map answer', () => {
  const live = { lat: 13.05, lng: 80.2, at: 't' };
  const [moved] = mergeMatched([row()], { d1: { id: 'd1', status: 'en_route', live, distance: 1.4, eta: 6 } });
  assert.deepEqual([moved.lat, moved.live_at, moved.distance_km, moved.eta_minutes], [13.05, 't', 1.4, 6]);
  const [declined] = mergeMatched([row()], { d1: { id: 'd1', status: 'declined', live } });
  assert.deepEqual([declined.lat, declined.live_at, declined.can_call], [13, null, false]);
  assert.deepEqual(mergeMatched([row()], {}), [row()]);
  assert.deepEqual(mergeMatched(undefined, {}), []);
});

test('movement alone does not ask the server again, a new status does', () => {
  const at = (extra) => matchedSignature({ d1: { id: 'd1', status: 'en_route', live: { lat: 1 }, ...extra } });
  assert.equal(at({}), at({ live: { lat: 2 } }));
  assert.notEqual(at({}), at({ status: 'donated' }));
  assert.notEqual(at({}), at({ live: null }));
});

test('a donor only looks live when they share their position', () => {
  assert.deepEqual(pinLook(row()), { tone: 'green', word: 'Said yes', live: false, pulse: false });
  assert.equal(pinLook(row({ live_at: 't', eta_minutes: 6 })).word, '6 min away');
  assert.equal(pinLook(row({ live_at: 't', arrived: true })).word, 'Arrived');
  assert.equal(pinLook(row({ status: 'ringing' })).tone, 'blue');
  assert.equal(pinLook(row({ status: 'no_answer' })).tone, 'muted');
  assert.equal(initials('Asha Rao'), 'AR');
});
