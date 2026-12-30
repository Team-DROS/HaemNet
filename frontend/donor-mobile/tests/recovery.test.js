import assert from 'node:assert/strict';
import { test } from 'node:test';

import { SEX_OPTIONS, cooldownDays, isSex, recoveryState, shouldAskSex } from '../components/recovery.js';

test('men rest 90 days, everyone else 120', () => {
  assert.equal(cooldownDays('male'), 90);
  for (const sex of ['female', 'undisclosed', null, undefined]) assert.equal(cooldownDays(sex), 120);
});

test('only the offered answers count', () => {
  for (const sex of SEX_OPTIONS) assert.ok(isSex(sex));
  for (const sex of [null, '', 'Male', 'x']) assert.ok(!isSex(sex));
});

test('no donation, or an unreadable date, means ready now', () => {
  for (const last of [null, undefined, '', 'not a date']) {
    const state = recoveryState(last, 'male', new Date(2026, 11, 25));
    assert.deepEqual(state, { total: 90, elapsed: null, remaining: 0, percent: 100, eligibleOn: null });
  }
});

test('the window counts calendar days and ends on the date shown', () => {
  const now = new Date(2026, 11, 25, 9, 0);
  assert.equal(recoveryState(new Date(2026, 11, 25, 23, 59), 'male', now).remaining, 90);
  assert.equal(recoveryState(new Date(2026, 11, 24, 23, 59), 'male', now).remaining, 89);
  const state = recoveryState(new Date(2026, 8, 27, 18, 0).toISOString(), 'male', now); // 89 days earlier
  assert.equal(state.elapsed, 89);
  assert.equal(state.remaining, 1);
  assert.deepEqual(state.eligibleOn, new Date(2026, 11, 26));
  assert.equal(recoveryState(new Date(2026, 8, 26), 'male', now).remaining, 0);
});

test('changing the answer changes the wait for the same donation', () => {
  const now = new Date(2026, 11, 25);
  const last = new Date(2026, 8, 20); // 96 days earlier
  assert.equal(recoveryState(last, 'male', now).remaining, 0);
  assert.equal(recoveryState(last, 'female', now).remaining, 24);
  assert.equal(recoveryState(last, 'male', now).percent, 100);
});

const asked = (extra) => shouldAskSex({
  isRegistered: true, sex: null, serverAnswer: null, skipped: false, hasRequests: false, onTrip: false, ...extra,
});

test('new donors are asked first, existing donors once', () => {
  assert.equal(asked({ isRegistered: false, serverAnswer: undefined }), true);
  assert.equal(asked({}), true);
  assert.equal(asked({ skipped: true }), false);
  for (const sex of SEX_OPTIONS) assert.equal(asked({ sex }), false);
});

test('the question never blocks an emergency, a trip or an older server', () => {
  assert.equal(asked({ hasRequests: true }), false);
  assert.equal(asked({ onTrip: true }), false);
  assert.equal(asked({ serverAnswer: undefined }), false);
});
