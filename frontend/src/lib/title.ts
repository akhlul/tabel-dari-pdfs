/**
 * Display-only title repair. BPS sometimes delivers titles with two words glued together
 * ("Penduduk Provinsi Lampunghasil Sensus Penduduk 2010"). The stored title is never changed:
 * edit forms, rename and exports keep the original; only list rows show this version.
 *
 * Deliberately narrow: a token is split only when it is <region name><connector word>, e.g. "Lampunghasil".
 * A generic "split before hasil" rule would damage real words such as "berhasil".
 */
const REGIONS = new Set([
  'aceh', 'sumatera', 'riau', 'jambi', 'bengkulu', 'lampung', 'bangka', 'belitung', 'banten', 'jawa', 'yogyakarta', 'jakarta',
  'bali', 'kalimantan', 'sulawesi', 'gorontalo', 'maluku', 'papua', 'indonesia', 'barat', 'timur', 'utara', 'selatan', 'tengah',
]);
const CONNECTORS = ['hasil', 'menurut', 'dalam', 'dengan', 'pada', 'tahun', 'dan', 'di'];
const GLUED = new RegExp(`^(.+?)(${CONNECTORS.join('|')})$`, 'i');

export function displayTitle(raw: string): string {
  return raw.replace(/\S+/g, (token) => {
    const m = GLUED.exec(token);
    return m && REGIONS.has(m[1]!.toLowerCase()) ? `${m[1]} ${m[2]}` : token;
  });
}
