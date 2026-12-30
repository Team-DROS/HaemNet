// Dispatch Map: which donors are near, who is being called, and who is on the way.
//
// Donors who are not part of the request are unnamed dots, and everyone is placed within about
// 1 km until they say yes and share their trip. The server enforces both; see backend/services/donor_map.py.

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import DonorMap from '../map/DonorMap';
import {
  ALL_GROUPS, countByGroup, dotCall, eligibility, filterDots, mergeMatched, requestGroups, sortDots,
} from '../map/mapData';
import { useDonorMap } from '../map/useDonorMap';
import { bg, BLOOD_GROUPS, color, font, STATUS, toneColor, toneText } from '../theme';
import {
  Button, EmptyState, formatElapsed, Label, LiveDot, Mono, Num, Pill, Segmented, StatusCell,
} from '../ui';
import { summarize } from '../useDispatchStore';

const NONE = [];
const LISTED = 60; // rows in the donor list; the map shows everyone

export default function DispatchMap({ store, compact }) {
  const { selected: em } = store;
  const [browsing, setBrowsing] = useState(false);
  const request = browsing ? null : em;
  const { data, error, refresh } = useDonorMap(store.loadMap, request);
  const [filter, setFilter] = useState(null); // null: the groups this request calls, or everyone
  const [selection, setSelection] = useState(null); // { donorId } on the request, or { ref } for a dot

  const requestId = request?.id;
  const carry = useRef(null); // a donor just called from "All donors nearby", kept when the view switches
  useEffect(() => { setFilter(null); setSelection(carry.current); carry.current = null; }, [requestId]);

  const called = request ? requestGroups(request.bloodGroup) : null;
  const shown = filter ?? (called || ALL_GROUPS);
  const shownKey = Array.isArray(shown) ? shown.join() : shown;
  const dots = useMemo(
    () => filterDots(data?.nearby, shownKey === ALL_GROUPS ? ALL_GROUPS : shownKey.split(',')), [data, shownKey],
  );
  const matchedRows = data?.requestId === requestId ? data?.matched : NONE;
  const liveDonors = request?.donors;
  const pins = useMemo(() => mergeMatched(matchedRows, liveDonors), [matchedRows, liveDonors]);
  const donors = useMemo(
    () => (liveDonors ? Object.values(liveDonors).sort((a, b) => (a.distance ?? 99) - (b.distance ?? 99)) : NONE),
    [liveDonors],
  );
  const select = useCallback((next) => setSelection(next), []);

  const dot = selection?.ref ? data?.nearby.find((d) => d.ref === selection.ref) : null;
  const donor = selection?.donorId ? donors.find((d) => d.id === selection.donorId) : null;
  const call = async (target) => {
    const id = await store.callDonor(em.id, target);
    if (browsing) { carry.current = { donorId: id }; setBrowsing(false); return; }
    setSelection({ donorId: id });
    refresh();
  };

  const list = (
    <View style={[s.left, compact && { width: '100%', borderRightWidth: 0, borderBottomWidth: 1 }]}>
      {em ? (
        <Segmented style={{ margin: 16, marginBottom: 0 }} value={browsing ? 'all' : 'request'} onChange={(v) => setBrowsing(v === 'all')}
          options={[{ value: 'request', label: 'This request' }, { value: 'all', label: 'All donors nearby' }]} />
      ) : null}
      {request ? (
        <RequestColumn store={store} donors={donors} donorId={donor?.id} onSelect={select} compact={compact} />
      ) : (
        <NearbyColumn data={data} dots={dots} filter={shown} onFilter={setFilter} selectedRef={dot?.ref} onSelect={select} compact={compact} />
      )}
    </View>
  );
  const map = (
    <View style={[s.mapCol, compact ? { height: 520 } : { flex: 1 }]}>
      {data ? (
        <DonorMap hospital={data.hospital} hospitalName={store.profile.name || 'the hospital'} radiusKm={data.radius_km}
          dots={dots} pins={pins} focus={requestId || null} selected={selection} onSelect={select} />
      ) : (
        <View style={s.mapMessage}>
          <Text style={s.small}>{error || 'Loading the map…'}</Text>
          {error ? <Button variant="secondary" onPress={refresh} style={{ marginTop: 12 }}>Try again</Button> : null}
        </View>
      )}
      {data ? <MapOverlay request={request} store={store} data={data} dots={dots} shown={shown} called={called} onFilter={setFilter} error={error} /> : null}
    </View>
  );
  const details = (
    <View style={[s.right, compact && { width: '100%', borderLeftWidth: 0 }]}>
      {donor ? <DonorDetail em={request} donor={donor} row={pins.find((p) => p.donor_id === donor.id)} onCall={call} />
        : dot ? <DotDetail key={dot.ref} dot={dot} request={em} onCall={call} />
          : <EmptyState title="Select a donor" body="Pick a donor on the map or from the list to see their distance, whether they can donate, and to call them." />}
    </View>
  );

  // Stacked: the map comes first, then whoever was picked on it, then the list.
  return compact ? (
    <ScrollView>
      {map}
      {donor || dot ? details : null}
      {list}
    </ScrollView>
  ) : (
    <View style={s.body}>
      {list}
      {map}
      {details}
    </View>
  );
}

// ── Left: request + donors by distance ───────────────────────────

function RequestColumn({ store, donors, donorId, onSelect, compact }) {
  const em = store.selected;
  const sm = summarize(em);
  const open = store.ordered.filter((e) => !e.closed);

  return (
    <View style={{ flex: compact ? undefined : 1, minHeight: 0 }}>
      <View style={{ padding: 16 }}>
        <Label>ACTIVE EMERGENCIES</Label>
        <View style={{ gap: 8, marginTop: 11 }}>
          {(open.length ? open : [em]).slice(0, 3).map((e) => {
            const active = e.id === em.id;
            const critical = e.urgency === 'critical' && !e.closed;
            const esm = summarize(e);
            return (
              <Pressable key={e.id} onPress={() => store.setSelectedId(e.id)} accessibilityRole="button"
                style={[s.emCard, active && (critical ? s.emCardCritical : s.emCardActive)]}>
                <View style={[s.row, { justifyContent: 'space-between' }]}>
                  <Text style={[s.emGroup, { color: critical ? color.red : color.amberText }]}>{bg(e.bloodGroup)}</Text>
                  <View style={[s.row, { gap: 6 }]}>
                    {!e.closed && <LiveDot tone={critical ? 'red' : 'amber'} size={6} />}
                    <Text style={[s.emUrgency, { color: critical ? color.redText : color.amberText }]}>{e.urgency.toUpperCase()}</Text>
                  </View>
                </View>
                <Text style={s.emMeta}>{e.units} unit{e.units > 1 ? 's' : ''} · elapsed {formatElapsed(store.now - e.createdAt)}</Text>
                <View style={[s.row, { gap: 14, marginTop: 8 }]}>
                  <Text style={[s.emStat, { color: color.blueText }]}>{esm.live} live</Text>
                  <Text style={[s.emStat, { color: color.greenText }]}>{esm.accepted} confirmed</Text>
                </View>
              </Pressable>
            );
          })}
        </View>
      </View>

      <View style={s.leftDivider} />
      <View style={[s.row, { justifyContent: 'space-between', paddingHorizontal: 16, paddingTop: 12, paddingBottom: 8 }]}>
        <Label>DONORS CALLED · {donors.length}</Label>
        <Text style={s.small}>{sm.accepted} confirmed</Text>
      </View>
      <ScrollView style={{ flex: 1, maxHeight: compact ? 320 : undefined }}>
        {donors.map((d) => {
          const meta = STATUS[d.status] || { tone: 'muted', label: d.status };
          const active = d.id === donorId;
          return (
            <Pressable key={d.id} onPress={() => onSelect({ donorId: d.id })} accessibilityRole="button"
              accessibilityState={{ selected: active }}
              style={({ hovered }) => [s.donorRow, active && { backgroundColor: color.selected }, hovered && !active && { backgroundColor: color.surface2 }]}>
              <LiveDot tone={meta.tone} size={8} pulse={!!meta.live} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={s.donorName} numberOfLines={1}>{d.name}</Text>
                <Text style={s.small}>{d.distance != null ? `${d.distance.toFixed(1)} km` : '—'} · {meta.label.toLowerCase()}</Text>
              </View>
              <Text style={[s.tag, { color: toneText[meta.tone] }]}>{meta.label.toUpperCase()}</Text>
            </Pressable>
          );
        })}
      </ScrollView>
    </View>
  );
}

// ── Left, with no request: donors nearby by blood group ──────────

function NearbyColumn({ data, dots, filter, onFilter, selectedRef, onSelect, compact }) {
  const counts = useMemo(() => countByGroup(data?.nearby, BLOOD_GROUPS), [data]);
  const listed = useMemo(() => sortDots(dots).slice(0, LISTED), [dots]);
  return (
    <View style={{ flex: compact ? undefined : 1, minHeight: 0 }}>
      <View style={{ padding: 16, paddingBottom: 12 }}>
        <Label>CAN DONATE NOW, BY BLOOD GROUP</Label>
        <View style={s.groupGrid}>
          {counts.map(({ group, ready, total }) => {
            const active = filter === group;
            return (
              <Pressable key={group} onPress={() => onFilter(active ? null : group)} accessibilityRole="button"
                accessibilityState={{ selected: active }} accessibilityLabel={`${bg(group)}: ${ready} of ${total} donors can donate now`}
                style={({ hovered }) => [s.groupCell, hovered && { borderColor: color.faint }, active && s.groupCellActive]}>
                <Text style={s.groupName}>{bg(group)}</Text>
                <Text style={s.small}><Text style={{ fontWeight: '700', color: color.text }}>{ready}</Text> of {total}</Text>
              </Pressable>
            );
          })}
        </View>
      </View>
      <View style={s.leftDivider} />
      <View style={{ paddingHorizontal: 16, paddingTop: 12, paddingBottom: 8 }}>
        <Label>{filter === ALL_GROUPS ? 'DONORS' : `${bg(filter)} DONORS`} WITHIN {data?.radius_km ?? 10} KM · {dots.length}</Label>
      </View>
      <ScrollView style={{ flex: 1, maxHeight: compact ? 320 : undefined }}>
        {listed.map((d) => {
          const can = eligibility(d);
          return (
            <Pressable key={d.ref} onPress={() => onSelect({ ref: d.ref })} accessibilityRole="button" accessibilityState={{ selected: d.ref === selectedRef }}
              style={({ hovered }) => [s.donorRow, d.ref === selectedRef && { backgroundColor: color.selected }, hovered && d.ref !== selectedRef && { backgroundColor: color.surface2 }]}>
              <Text style={s.rowGroup}>{bg(d.blood_group)}</Text>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={[s.donorName, { color: toneText[can.tone] }]} numberOfLines={1}>{can.label}</Text>
                <Text style={s.small}>about {d.distance_km.toFixed(1)} km</Text>
              </View>
            </Pressable>
          );
        })}
        {data && !listed.length ? <Text style={[s.small, { padding: 16 }]}>No donors here yet.</Text> : null}
        {dots.length > listed.length ? <Text style={[s.small, { padding: 16 }]}>The {listed.length} closest are listed. The map shows all {dots.length}.</Text> : null}
      </ScrollView>
    </View>
  );
}

// ── Centre: what sits on top of the map ──────────────────────────

function MapOverlay({ request, store, data, dots, shown, called, onFilter, error }) {
  const sm = request ? summarize(request) : null;
  const ready = dots.filter((d) => d.state === 'ready').length;
  return (
    <>
      <View style={s.topOverlay} pointerEvents="box-none">
        <View style={s.hospitalCard}>
          <View style={{ minWidth: 0 }}>
            <Text style={s.hospitalName} numberOfLines={1}>{store.profile.name || 'Hospital'}</Text>
            <Text style={s.small} numberOfLines={1}>{request?.address || store.profile.location || ''} · {data.radius_km} km around you</Text>
          </View>
        </View>
        <View style={{ gap: 8, alignItems: 'flex-end' }}>
          <View style={s.counts}>
            {request ? (
              <>
                <CountCell n={sm.live} label="Calling" tone="blue" />
                <CountCell n={sm.accepted} label="Said yes" tone="green" />
              </>
            ) : null}
            <CountCell n={ready} label={request ? 'More can donate' : 'Can donate now'} />
          </View>
          {called ? (
            <Segmented style={s.floating} value={shown === ALL_GROUPS ? ALL_GROUPS : 'called'} onChange={(v) => onFilter(v === ALL_GROUPS ? ALL_GROUPS : null)}
              options={[{ value: 'called', label: `${bg(request.bloodGroup)} only` }, { value: ALL_GROUPS, label: 'All groups' }]} />
          ) : null}
        </View>
      </View>

      <View style={s.legend} pointerEvents="none">
        <View style={s.legendItems}>
          <LegendDot style={{ backgroundColor: color.primary, borderColor: color.surface }} label={`Called first (closest ${data.calls_per_request} of a group)`} />
          <LegendDot style={{ backgroundColor: color.surface, borderColor: color.text2 }} label="Can donate now" />
          <LegendDot style={{ backgroundColor: color.amber, borderColor: color.surface }} label="Recovering" />
          <LegendDot style={{ backgroundColor: color.slateLight, borderColor: color.surface }} label="Not taking calls" />
          {request ? (
            <>
              <LegendDot round style={{ backgroundColor: color.blueText, borderColor: color.surface }} label="Calling" />
              <LegendDot round style={{ backgroundColor: color.greenText, borderColor: color.surface }} label="Said yes" />
              <LegendDot round style={{ backgroundColor: color.muted, borderColor: color.surface }} label="No answer or no" />
            </>
          ) : null}
        </View>
        <Text style={[s.small, { marginTop: 8 }]}>
          Donors are placed within about 1 km of where they are. A donor on the way who shares their trip is shown exactly.
          {data.truncated ? ` Only the closest ${data.nearby.length} donors are shown.` : ''}
        </Text>
        {error ? <Text style={[s.small, { marginTop: 4, color: color.amberText }]}>Could not refresh: {error}</Text> : null}
      </View>
    </>
  );
}

function LegendDot({ style, label, round = false }) {
  return (
    <View style={[s.row, { gap: 6 }]}>
      <View style={[{ width: round ? 12 : 16, height: 12, borderRadius: 6, borderWidth: 1.5 }, style]} />
      <Text style={s.small}>{label}</Text>
    </View>
  );
}

function CountCell({ n, label, tone }) {
  return (
    <View style={s.countCell}>
      <Num size={16} tone={tone}>{n}</Num>
      <Text style={[s.small, { marginTop: 3 }]}>{label}</Text>
    </View>
  );
}

// ── Right: selected donor ────────────────────────────────────────

// Rings one donor through HaemNet. Staff never see the number.
function CallButton({ allowed, note, onCall }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(null);
  const press = async () => {
    setBusy(true); setProblem(null);
    try { await onCall(); } catch (e) { setProblem(e.message); }
    setBusy(false);
  };
  const message = problem || note;
  return (
    <View style={{ gap: 8 }}>
      <Button onPress={press} disabled={!allowed || busy}>{busy ? 'Placing the call…' : 'Call this donor'}</Button>
      {message ? <Text style={[s.small, { lineHeight: 17 }, problem && { color: color.redText }]} accessibilityRole={problem ? 'alert' : undefined}>{message}</Text>
        : <Text style={[s.small, { lineHeight: 17 }]}>HaemNet calls them in their own language. Their number stays hidden.</Text>}
    </View>
  );
}

function DotDetail({ dot, request, onCall }) {
  const can = eligibility(dot);
  const { allowed, note } = dotCall(dot, request);
  return (
    <View style={{ padding: 20, gap: 20 }}>
      <View>
        <Label>DONOR NEARBY</Label>
        <Text style={s.detailName}>{bg(dot.blood_group)} donor</Text>
        <Text style={[s.small, { marginTop: 4 }]}>Their name is shown once they are part of a request.</Text>
      </View>
      <View style={{ gap: 11 }}>
        <Fact label="Eligibility" value={can.label} tone={can.tone} />
        <Fact label="Distance" value={`About ${dot.distance_km.toFixed(1)} km`} />
        {dot.called_first ? <Fact label={`If you request ${bg(dot.blood_group)}`} value="Called in the first round" /> : null}
      </View>
      <CallButton allowed={allowed} note={note} onCall={() => onCall({ ref: dot.ref })} />
    </View>
  );
}

function DonorDetail({ em, donor, row, onCall }) {
  const meta = STATUS[donor.status] || { tone: 'muted', label: donor.status };
  const can = row ? eligibility(row) : null;
  const sharing = Boolean(donor.live || row?.live_at);
  const history = em.events.filter((ev) => ev.donorId === donor.id || (ev.donorIds || []).includes(donor.id)).slice(0, 8);

  return (
    <View style={{ flex: 1, minHeight: 0 }}>
      <View style={{ padding: 20 }}>
        <View style={[s.row, { justifyContent: 'space-between', alignItems: 'flex-start' }]}>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Label>SELECTED DONOR</Label>
            <Text style={s.detailName} numberOfLines={1}>{donor.name}</Text>
            <Mono style={{ marginTop: 3 }}>{donor.id.slice(0, 8)}</Mono>
          </View>
          <Pill tone={meta.tone}>{meta.label.toUpperCase()}</Pill>
        </View>

        <View style={[s.row, { alignItems: 'flex-end', gap: 26, marginTop: 20 }]}>
          <View>
            <Text style={[s.detailGroup, { color: em.urgency === 'critical' ? color.red : color.text }]}>{bg(em.bloodGroup)}</Text>
            <Text style={[s.small, { marginTop: 6 }]}>Blood group</Text>
          </View>
          <View>
            <Num size={26}>{donor.distance != null ? `${donor.distance.toFixed(1)} km` : '—'}</Num>
            <Text style={[s.small, { marginTop: 6 }]}>Distance</Text>
          </View>
          <View>
            <Num size={26} tone={donor.eta != null ? 'green' : undefined}>{donor.eta != null ? `${donor.eta} min` : '—'}</Num>
            <Text style={[s.small, { marginTop: 6 }]}>ETA</Text>
          </View>
        </View>
      </View>

      <View style={s.stateBand}>
        <StatusCell status={donor.status} />
        <Text style={[s.small, { marginTop: 4 }]}>
          Last update {new Date(donor.updatedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
        </Text>
      </View>

      <View style={{ padding: 20, gap: 11, borderBottomWidth: 1, borderBottomColor: color.borderSoft }}>
        <Fact label="Contact method" value={donor.status === 'en_route' && !history.some((h) => h.kind === 'call') ? 'App or AI voice' : 'AI voice call'} />
        <Fact label="Language" value={donor.language ? donor.language[0].toUpperCase() + donor.language.slice(1) : '—'} />
        {can ? <Fact label="Eligibility" value={can.label} tone={can.tone} /> : null}
        <Fact label="Location" value={donor.arrived ? 'Arrived' : sharing ? 'Live, shared by the donor' : 'Within about 1 km'} tone={sharing || donor.arrived ? 'green' : undefined} />
        <Fact label="Matched to" value={`${bg(em.bloodGroup)} · ${em.units} unit${em.units > 1 ? 's' : ''}`} />
      </View>

      {row && !em.closed ? (
        <View style={{ padding: 20, borderBottomWidth: 1, borderBottomColor: color.borderSoft }}>
          <CallButton key={donor.id} allowed={row.can_call} note={row.call_note} onCall={() => onCall({ donor_id: donor.id })} />
        </View>
      ) : null}

      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 20 }}>
        <Label>CALL HISTORY</Label>
        <View style={{ marginTop: 14 }}>
          {history.length === 0 ? (
            <Text style={s.small}>Calling started for this donor; outcomes will appear here.</Text>
          ) : history.map((ev, i) => (
            <View key={ev.id} style={s.row}>
              <View style={{ alignSelf: 'stretch', flexDirection: 'row' }}>
                <Mono style={{ width: 40, textAlign: 'right', marginRight: 10 }}>
                  {new Date(ev.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                </Mono>
                <View style={{ width: 12, alignItems: 'center' }}>
                  <View style={[s.histDot, { backgroundColor: toneColor[ev.tone] || color.disabled }]} />
                  {i < history.length - 1 && <View style={s.histLine} />}
                </View>
              </View>
              <View style={{ flex: 1, paddingLeft: 11, paddingBottom: 14 }}>
                <Text style={s.histTitle}>{ev.title}</Text>
                {ev.sub ? <Text style={[s.small, { marginTop: 2 }]}>{ev.sub}</Text> : null}
              </View>
            </View>
          ))}
        </View>
      </ScrollView>
    </View>
  );
}

function Fact({ label, value, tone }) {
  return (
    <View style={[s.row, { justifyContent: 'space-between' }]}>
      <Text style={s.factLabel}>{label}</Text>
      <Text style={[s.factValue, tone && { color: toneText[tone] }]}>{value}</Text>
    </View>
  );
}

const shadow = Platform.OS === 'web' ? { boxShadow: '0 1px 3px rgba(16,24,40,0.08)' } : { elevation: 2 };

const s = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  body: { flex: 1, flexDirection: 'row', minHeight: 0 },
  small: { fontFamily: font.body, fontSize: 11.5, color: color.muted },

  left: { width: 272, backgroundColor: color.surface, borderRightWidth: 1, borderRightColor: color.border },
  leftDivider: { height: 1, backgroundColor: color.borderSoft },
  emCard: { padding: 12, borderRadius: 9, borderWidth: 1, borderColor: color.border },
  emCardActive: { backgroundColor: color.selected, borderColor: color.border },
  emCardCritical: { backgroundColor: color.redBand, borderColor: color.redBorder },
  emGroup: { fontFamily: font.display, fontSize: 19, fontWeight: '700' },
  emUrgency: { fontFamily: font.body, fontSize: 10.5, fontWeight: '700', letterSpacing: 0.6 },
  emMeta: { fontFamily: font.body, fontSize: 11.5, color: color.text2, marginTop: 6 },
  emStat: { fontFamily: font.body, fontSize: 11.5, fontWeight: '600' },
  groupGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 11 },
  groupCell: { width: '22.5%', alignItems: 'center', paddingVertical: 8, borderRadius: 8, borderWidth: 1, borderColor: color.border },
  groupCellActive: { borderColor: color.primary, backgroundColor: color.selected },
  groupName: { fontFamily: font.display, fontSize: 15, fontWeight: '700', color: color.text },
  rowGroup: { fontFamily: font.display, fontSize: 14, fontWeight: '700', color: color.text, width: 36 },
  donorRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 16, paddingVertical: 10 },
  donorName: { fontFamily: font.body, fontSize: 12.5, fontWeight: '600', color: color.text },
  tag: { fontFamily: font.body, fontSize: 9.5, fontWeight: '600', letterSpacing: 0.4 },

  mapCol: { position: 'relative', backgroundColor: color.track, minWidth: 0 },
  mapMessage: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  floating: { backgroundColor: color.surface, borderWidth: 1, borderColor: color.border, ...shadow },
  legend: { position: 'absolute', left: 16, bottom: 16, maxWidth: 470, backgroundColor: color.surface, borderRadius: 10, borderWidth: 1, borderColor: color.border, paddingVertical: 11, paddingHorizontal: 14, ...shadow },
  legendItems: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 7 },
  topOverlay: { position: 'absolute', top: 16, left: 16, right: 16, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 },
  hospitalCard: { flexDirection: 'row', alignItems: 'center', gap: 11, backgroundColor: color.surface, borderRadius: 10, borderWidth: 1, borderColor: color.border, paddingVertical: 10, paddingHorizontal: 13, maxWidth: 380, ...shadow },
  hospitalName: { fontFamily: font.display, fontSize: 14, fontWeight: '600', color: color.text },
  counts: { flexDirection: 'row', backgroundColor: color.surface, borderRadius: 10, borderWidth: 1, borderColor: color.border, overflow: 'hidden', ...shadow },
  countCell: { paddingVertical: 9, paddingHorizontal: 15, alignItems: 'center', borderRightWidth: 1, borderRightColor: color.borderSoft },

  right: { width: 336, backgroundColor: color.surface, borderLeftWidth: 1, borderLeftColor: color.border },
  detailName: { fontFamily: font.display, fontSize: 19, fontWeight: '600', color: color.text, marginTop: 7 },
  detailGroup: { fontFamily: font.display, fontSize: 36, fontWeight: '700', letterSpacing: -1, lineHeight: 38 },
  stateBand: { paddingHorizontal: 20, paddingVertical: 14, backgroundColor: color.surface2, borderTopWidth: 1, borderBottomWidth: 1, borderColor: color.borderSoft },
  factLabel: { fontFamily: font.body, fontSize: 12.5, color: color.text2 },
  factValue: { fontFamily: font.body, fontSize: 12.5, fontWeight: '600', color: color.text },
  histDot: { width: 9, height: 9, borderRadius: 5, marginTop: 3 },
  histLine: { flex: 1, width: 1.5, backgroundColor: color.borderSoft, marginVertical: 4 },
  histTitle: { fontFamily: font.body, fontSize: 12.5, fontWeight: '600', color: color.text },
});
