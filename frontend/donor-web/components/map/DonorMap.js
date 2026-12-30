// The donor map is a web feature: Leaflet draws it (see DonorMap.web.js).
import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { color, font } from '../theme';

export default function DonorMap() {
  return (
    <View style={s.fallback}><Text style={s.text}>The map is available on the web dashboard.</Text></View>
  );
}

const s = StyleSheet.create({
  fallback: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  text: { fontFamily: font.body, fontSize: 12, color: color.muted },
});
