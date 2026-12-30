// How long a donor rests between donations, and when to ask for the answer that decides it.
//
// The numbers match backend/schemas/cooldown.py: 90 days for men and 120 for women, from India's
// National Blood Transfusion Council guidelines. Anyone who has not said waits the longer time.
// Kept free of React so it can be tested with `npm test`; the wording lives in the i18n tables.

const MS_IN_A_DAY = 24 * 60 * 60 * 1000;

// Shown in this order; the text is `sex.<value>`.
export const SEX_OPTIONS = ['male', 'female', 'undisclosed'];

export const isSex = (value) => SEX_OPTIONS.includes(value);

export const cooldownDays = (sex) => (sex === 'male' ? 90 : 120);

/**
 * Where the donor is in their recovery window, counted in calendar days.
 * @returns {{ total: number, elapsed: number|null, remaining: number, percent: number, eligibleOn: Date|null }}
 *   elapsed and eligibleOn are null when there is no donation on record.
 */
export function recoveryState(lastDonated, sex, now = new Date()) {
  const total = cooldownDays(sex);
  const last = lastDonated instanceof Date ? lastDonated : new Date(lastDonated || NaN);
  if (Number.isNaN(last.getTime())) return { total, elapsed: null, remaining: 0, percent: 100, eligibleOn: null };
  const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const elapsed = Math.max(0, Math.round((startOfDay(now) - startOfDay(last)) / MS_IN_A_DAY));
  const eligibleOn = startOfDay(last);
  eligibleOn.setDate(eligibleOn.getDate() + total);
  return {
    total,
    elapsed,
    remaining: Math.max(0, total - elapsed),
    percent: Math.min(100, (elapsed / total) * 100),
    eligibleOn,
  };
}

/**
 * Whether to open the page that asks for the donor's sex.
 * New donors answer it before the profile form. Donors who joined earlier are asked once the server
 * says it has no answer (`sex: null`; a server too old to know the question sends nothing), but
 * never in the way of an emergency request or a trip to the hospital.
 */
export function shouldAskSex({ isRegistered, sex, serverAnswer, skipped, hasRequests, onTrip }) {
  if (isSex(sex)) return false;
  if (!isRegistered) return true;
  return serverAnswer === null && !skipped && !hasRequests && !onTrip;
}
