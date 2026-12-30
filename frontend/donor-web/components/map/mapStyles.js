// Styles for the parts of the map Leaflet draws outside React. Colours are the dashboard's own
// theme variables, so the map follows light and dark mode without being redrawn.

export const MAP_CSS = `
.hn-map { background: var(--hn-track); font-family: 'IBM Plex Sans', system-ui, sans-serif; outline-offset: -3px; }
.hn-map .leaflet-tile-pane { filter: var(--hn-map-filter, saturate(.35) contrast(.95) brightness(1.03)); }
.hn-map .leaflet-control-attribution { background: var(--hn-surface); color: var(--hn-muted); font-size: 10.5px; opacity: .9; }
.hn-map .leaflet-control-attribution a { color: var(--hn-text2); }
.hn-map .leaflet-bar a { background: var(--hn-surface); color: var(--hn-text); border-color: var(--hn-border); }
.hn-map .leaflet-bar a:hover { background: var(--hn-surface2); }
.hn-map .leaflet-marker-icon:focus-visible { outline: 3px solid var(--hn-blue); outline-offset: 2px; border-radius: 12px; }
.hn-reach { stroke: var(--hn-text2); stroke-opacity: .55; fill: var(--hn-text); fill-opacity: .03; }

.hn-hospital { width: 34px; height: 34px; border-radius: 9px; background: var(--hn-red); color: #fff; font: 700 23px/33px 'Space Grotesk', sans-serif; text-align: center; box-shadow: 0 0 0 3px var(--hn-surface), 0 4px 12px rgba(16,24,40,.3); }

.hn-dot { box-sizing: border-box; min-width: 28px; height: 21px; padding: 0 5px; border-radius: 11px; font: 600 11px/18px 'IBM Plex Sans', sans-serif; text-align: center; white-space: nowrap; transform: translate(-50%, -50%); position: absolute; border: 1.5px solid; transition: box-shadow .15s; }
.hn-dot.ready { background: var(--hn-surface); color: var(--hn-text); border-color: var(--hn-text2); }
.hn-dot.first { background: var(--hn-primary); color: #fff; border-color: var(--hn-surface); }
.hn-dot.recovering { background: var(--hn-amberSurface); color: var(--hn-amberText); border-color: var(--hn-amber); border-style: dashed; }
.hn-dot.unavailable { background: var(--hn-track); color: var(--hn-muted); border-color: var(--hn-disabled); }
.hn-dot:hover, .hn-dot.selected { box-shadow: 0 0 0 3px var(--hn-blue); }
.hn-crowded .hn-dot { min-width: 0; width: 12px; height: 12px; padding: 0; font-size: 0; }
.hn-crowded .hn-dot.recovering { background: var(--hn-amber); border: 1.5px solid var(--hn-surface); }
.hn-crowded .hn-dot.unavailable { background: var(--hn-slateLight); border: 1.5px solid var(--hn-surface); }

.hn-pin { position: absolute; transform: translate(-50%, -50%); display: flex; align-items: center; gap: 6px; }
.hn-pin b { box-sizing: border-box; width: 30px; height: 30px; border-radius: 15px; border: 2.5px solid var(--hn-surface); color: #fff; font: 700 11px/25px 'IBM Plex Sans', sans-serif; text-align: center; box-shadow: 0 2px 6px rgba(16,24,40,.28); position: relative; }
.hn-pin.green b { background: var(--hn-greenText); } .hn-pin.blue b { background: var(--hn-blueText); } .hn-pin.muted b { background: var(--hn-muted); }
.hn-pin.selected b { box-shadow: 0 0 0 3px var(--hn-blue); }
.hn-pin span { display: none; background: var(--hn-surface); color: var(--hn-text); border: 1px solid var(--hn-border); border-radius: 7px; padding: 2px 8px; font-size: 11.5px; font-weight: 600; white-space: nowrap; box-shadow: 0 2px 6px rgba(16,24,40,.12); }
.hn-pin.live span, .hn-pin.selected span, .hn-pin:hover span { display: block; }
.hn-pin i { position: absolute; left: 0; top: 0; width: 30px; height: 30px; border-radius: 15px; animation: hn-pulse 1.8s ease-out infinite; }
.hn-pin.green i { background: var(--hn-green); } .hn-pin.blue i { background: var(--hn-blue); }
/* A live donor glides between updates. Off while zooming, when Leaflet moves every marker itself. */
.hn-map:not(.leaflet-zoom-anim) .hn-live-marker { transition: transform 1.2s cubic-bezier(.3,.1,.2,1); }
@keyframes hn-pulse { from { transform: scale(1); opacity: .5; } to { transform: scale(2.3); opacity: 0; } }
@media (prefers-reduced-motion: reduce) {
  .hn-pin i { animation: none; opacity: .3; transform: scale(1.35); }
  .hn-map .hn-live-marker { transition: none !important; }
}
/* On dark tiles the solid status colours need dark ink. */
:root[style*="color-scheme: dark"] .hn-pin b { color: #0B1220; }
`;
