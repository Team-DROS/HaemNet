// Sends the donor's position during a trip, also while they use another app such as Maps.
//
// On Android this is a foreground service: the system shows a notification the whole time, it can only
// be started from the open app, and it ends if the app is closed. The app never asks for background
// location access. On iOS and in the web preview positions are sent while the app is open.
//
// The task must be defined when the app starts, so app/_layout.js imports this file.
// Positions are sent and forgotten: never stored on the phone and never logged.

import AsyncStorage from '@react-native-async-storage/async-storage';
import axios from 'axios';
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';
import { Platform } from 'react-native';
import { API_URL } from './config';
import { loadSession } from './session';
import { MIN_GAP_MS, SHARE_EVERY_MS, afterSending, isDue, newestPoint } from './tripSharing';

const TASK = 'haemnet-trip-location';
const SHARING_KEY = '@haemnet_sharing_trip'; // dispatch ID of the trip being shared
const OPTIONS = { accuracy: Location.Accuracy.High, timeInterval: SHARE_EVERY_MS, distanceInterval: 0 };

let lastSent = 0;
let watcher = null;
let onEnded = null;

/** Called with the reason when sharing stops by itself. */
export function listenForSharingEnd(callback) {
  onEnded = callback;
  return () => { if (onEnded === callback) onEnded = null; };
}

async function send(locations) {
  const point = newestPoint(locations);
  if (!point || !isDue(lastSent, Date.now(), MIN_GAP_MS)) return;
  lastSent = Date.now();
  const dispatchId = await sharingTrip();
  const session = dispatchId ? await loadSession() : null;
  if (!session) { await stopSending(); return; }
  let answer;
  try {
    const res = await axios.post(`${API_URL}/api/donor/trips/${encodeURIComponent(dispatchId)}/position`, point, {
      headers: { Authorization: `Bearer ${session.token}` }, timeout: 20000,
    });
    answer = afterSending({ data: res.data });
  } catch (err) {
    answer = afterSending({ status: err.response?.status || 0 });
  }
  // The donor may have stopped, or started another trip, while this was on its way.
  if (answer.keep || (await sharingTrip()) !== dispatchId) return;
  await stopSending();
  onEnded?.(answer.reason);
}

if (Platform.OS === 'android') {
  TaskManager.defineTask(TASK, async ({ data, error }) => {
    if (!error) await send(data?.locations);
  });
}

export async function sharingTrip() {
  return AsyncStorage.getItem(SHARING_KEY).catch(() => null);
}

/** Whether positions of this trip are being sent from this phone right now. */
export async function isSending(dispatchId) {
  if ((await sharingTrip()) !== dispatchId) return false;
  if (Platform.OS !== 'android') return Boolean(watcher);
  return Location.hasStartedLocationUpdatesAsync(TASK).catch(() => false);
}

/** Start sending. The app must be open and location allowed. Throws if the phone refuses. */
export async function startSending(dispatchId, notification) {
  await stopSending();
  await AsyncStorage.setItem(SHARING_KEY, dispatchId);
  lastSent = 0;
  try {
    if (Platform.OS === 'android') {
      await Location.startLocationUpdatesAsync(TASK, {
        ...OPTIONS,
        foregroundService: {
          notificationTitle: notification.title,
          notificationBody: notification.body,
          notificationColor: '#0E9B6C',
          killServiceOnDestroy: true,
        },
      });
    } else {
      watcher = await Location.watchPositionAsync(OPTIONS, (location) => { send([location]); });
    }
  } catch (err) {
    await stopSending();
    throw err;
  }
}

export async function stopSending() {
  await AsyncStorage.removeItem(SHARING_KEY).catch(() => {});
  try {
    watcher?.remove();
  } catch {
    // Expo's web version throws here. Nothing more is sent anyway: send() checks SHARING_KEY.
  }
  watcher = null;
  if (Platform.OS !== 'android') return;
  const running = await Location.hasStartedLocationUpdatesAsync(TASK).catch(() => false);
  if (running) await Location.stopLocationUpdatesAsync(TASK).catch(() => {});
}
