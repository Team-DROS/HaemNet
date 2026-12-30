// The map itself. Leaflet is downloaded the first time the map tab opens, so it costs the rest of
// the dashboard nothing. This file only draws; what may be shown is decided by the server.

import React, { useEffect, useRef, useState } from 'react';
import { bg } from '../theme';
import { eligibility, initials, pinLook } from './mapData';
import { MAP_CSS } from './mapStyles';

// OpenStreetMap's public tiles suit light use. Point this at our own or a paid tile server as usage grows.
const TILES = process.env.EXPO_PUBLIC_MAP_TILES_URL || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const ATTRIBUTION = process.env.EXPO_PUBLIC_MAP_ATTRIBUTION
  || '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors';
// With many donors on screen, labels overlap until this zoom level; show plain dots instead.
const CROWD = 120;
const LABEL_ZOOM = 14;

const escape = (text) => String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export default function DonorMap({ hospital, hospitalName, radiusKm, dots, pins, focus, selected, onSelect }) {
  const box = useRef(null);
  const view = useRef(null); // { L, map, dotLayer, pinLayer, pinById }
  const fitted = useRef(undefined); // what the map was last zoomed to
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const select = useRef(onSelect);
  select.current = onSelect;

  // Create the map once, when the hospital's position is known.
  const { lat, lng } = hospital;
  useEffect(() => {
    let cancelled = false;
    let map = null;
    let resize = null;
    (async () => {
      try {
        const [module] = await Promise.all([import('leaflet'), import('leaflet/dist/leaflet.css')]);
        if (cancelled || !box.current) return;
        const L = module.default || module;
        map = L.map(box.current, { zoomControl: false, attributionControl: true });
        map.attributionControl.setPrefix(false);
        L.control.zoom({ position: 'bottomright' }).addTo(map);
        L.tileLayer(TILES, { attribution: ATTRIBUTION, maxZoom: 18 }).addTo(map);
        const reach = L.circle([lat, lng], { radius: radiusKm * 1000, className: 'hn-reach', weight: 1.5, dashArray: '5 6', interactive: false });
        map.fitBounds(L.latLng(lat, lng).toBounds(radiusKm * 2000), { animate: false });
        fitted.current = null;
        reach.addTo(map);
        L.marker([lat, lng], {
          icon: L.divIcon({ className: '', html: '<div class="hn-hospital">+</div>', iconSize: [34, 34], iconAnchor: [17, 17] }),
          interactive: false, keyboard: false, zIndexOffset: 500,
        }).addTo(map);
        view.current = { L, map, dotLayer: L.layerGroup().addTo(map), pinLayer: L.layerGroup().addTo(map), pinById: new Map() };
        resize = new ResizeObserver(() => map.invalidateSize());
        resize.observe(box.current);
        setReady(true);
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
      if (resize) resize.disconnect();
      if (map) map.remove();
      view.current = null;
      setReady(false);
    };
  }, [lat, lng, radiusKm]);

  // Zoom to a request's donors when it opens, and back out for everyone. After that the view is the user's.
  useEffect(() => {
    if (!ready || !view.current || fitted.current === focus || (focus && !pins.length)) return;
    const { L, map } = view.current;
    const bounds = focus
      ? L.latLngBounds([[lat, lng], ...pins.map((p) => [p.lat, p.lng])])
      : L.latLng(lat, lng).toBounds(radiusKm * 2000);
    // Room for the cards that sit on top of the map.
    map.fitBounds(bounds, focus ? { maxZoom: 14, paddingTopLeft: [60, 130], paddingBottomRight: [90, 150] } : {});
    fitted.current = focus;
  }, [ready, focus, pins, lat, lng, radiusKm]);

  // Bring a donor picked from the list into view.
  const chosen = selected?.ref ? dots.find((d) => d.ref === selected.ref) : pins.find((p) => p.donor_id === selected?.donorId);
  const chosenKey = chosen ? chosen.ref || chosen.donor_id : null;
  const chosenAt = useRef(null);
  chosenAt.current = chosen;
  useEffect(() => {
    if (!ready || !view.current || !chosenKey) return;
    const { map } = view.current;
    const at = [chosenAt.current.lat, chosenAt.current.lng];
    if (!map.getBounds().pad(-0.15).contains(at)) map.panTo(at);
  }, [ready, chosenKey]);

  // Unnamed donors.
  const selectedRef = selected?.ref || null;
  useEffect(() => {
    if (!ready || !view.current) return;
    const { L, dotLayer } = view.current;
    dotLayer.clearLayers();
    dots.forEach((dot) => {
      const look = dot.state === 'ready' && dot.called_first ? 'ready first' : dot.state;
      const label = `${bg(dot.blood_group)} donor, about ${dot.distance_km} km away. ${eligibility(dot).label}.`;
      L.marker([dot.lat, dot.lng], {
        icon: L.divIcon({
          className: '', iconSize: [0, 0],
          html: `<div class="hn-dot ${look}${dot.ref === selectedRef ? ' selected' : ''}">${escape(bg(dot.blood_group))}</div>`,
        }),
        title: label, alt: label, zIndexOffset: dot.ref === selectedRef ? 400 : dot.state === 'ready' ? 0 : -200,
      }).on('click', () => select.current({ ref: dot.ref })).addTo(dotLayer);
    });
  }, [ready, dots, selectedRef]);

  useEffect(() => {
    if (!ready || !view.current) return undefined;
    const { map } = view.current;
    const update = () => box.current?.classList.toggle('hn-crowded', dots.length > CROWD && map.getZoom() < LABEL_ZOOM);
    update();
    map.on('zoomend', update);
    return () => map.off('zoomend', update);
  }, [ready, dots.length]);

  // The request's donors. Markers are kept between updates so a moving donor glides instead of jumping.
  const selectedId = selected?.donorId || null;
  useEffect(() => {
    if (!ready || !view.current) return;
    const { L, pinLayer, pinById } = view.current;
    const seen = new Set();
    pins.forEach((donor) => {
      seen.add(donor.donor_id);
      const look = pinLook(donor);
      const label = `${donor.name}, ${look.word}`;
      const icon = L.divIcon({
        className: look.live ? 'hn-live-marker' : '', iconSize: [0, 0],
        html: `<div class="hn-pin ${look.tone}${look.live ? ' live' : ''}${donor.donor_id === selectedId ? ' selected' : ''}">`
          + `${look.pulse ? '<i></i>' : ''}<b>${escape(initials(donor.name))}</b><span>${escape(label)}</span></div>`,
      });
      const key = `${look.tone}|${label}|${look.live}|${look.pulse}|${donor.donor_id === selectedId}`;
      const zIndexOffset = donor.donor_id === selectedId ? 900 : look.tone === 'green' ? 800 : look.tone === 'blue' ? 700 : 600;
      const known = pinById.get(donor.donor_id);
      if (known) {
        known.marker.setLatLng([donor.lat, donor.lng]);
        if (known.key !== key) { known.marker.setIcon(icon); known.marker.setZIndexOffset(zIndexOffset); known.key = key; }
        return;
      }
      const marker = L.marker([donor.lat, donor.lng], { icon, title: label, alt: label, zIndexOffset })
        .on('click', () => select.current({ donorId: donor.donor_id })).addTo(pinLayer);
      pinById.set(donor.donor_id, { marker, key });
    });
    pinById.forEach(({ marker }, id) => { if (!seen.has(id)) { pinLayer.removeLayer(marker); pinById.delete(id); } });
  }, [ready, pins, selectedId]);

  return (
    <>
      <style>{MAP_CSS}</style>
      <div ref={box} className="hn-map" role="application" aria-label={`Map of donors around ${hospitalName}`}
        style={{ position: 'absolute', inset: 0, zIndex: 0 }} />
      {failed ? (
        <div role="alert" style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', color: 'var(--hn-text2)', fontFamily: 'IBM Plex Sans, system-ui, sans-serif', fontSize: 13 }}>
          The map could not be loaded. Check your connection and open this tab again.
        </div>
      ) : null}
    </>
  );
}
