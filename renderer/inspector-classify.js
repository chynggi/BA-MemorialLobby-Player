// Pure semantic classifier for Spine bones and slots across all Memorial Lobbies.
// Zero DOM / Pixi dependencies so it can be unit-tested directly in Node.

export const CATEGORIES = [
  { id: 'face',   label: '얼굴',       color: '#ff8fb1' },
  { id: 'hair',   label: '머리카락',   color: '#c792ea' },
  { id: 'body',   label: '몸통',       color: '#ffd166' },
  { id: 'outfit', label: '의상·장식',  color: '#64dfdf' },
  { id: 'wing',   label: '날개·헤일로', color: '#a8dadc' },
  { id: 'bg',     label: '배경·하늘',  color: '#72a8ff' },
  { id: 'ground', label: '바닥·물',    color: '#6ee7b7' },
  { id: 'fx',     label: '빛·효과',    color: '#fde047' },
  { id: 'other',  label: '기타',       color: '#9ca3af' },
];

// Ordered rules: more specific semantic categories checked before broad ones (e.g. body/bg).
const RULES = [
  {
    id: 'fx',
    re: /(?:^|[^a-z])(light|glow|flare|bloom|spark|shine|ray|shadow|shade|fx|eff|effect|dust|mist|fog|smoke|bubble|lens|vignette|overlay|glitter|kirakira|aura|rim|highlight|particle|petal|snow|rain|sunbeam|godray)(?:$|[^a-z])/i,
  },
  {
    id: 'wing',
    re: /(?:^|[^a-z])(wing|halo|feather|tail|horn|angel|demon)(?:$|[^a-z])/i,
  },
  {
    id: 'hair',
    re: /(?:^|[^a-z])(hair|ahoge|bangs|ponytail|twin|braid|sidehair|backhair|fronthair|forehair|bun|curl|strand|lock|mane)(?:$|[^a-z])/i,
  },
  {
    id: 'face',
    re: /(?:^|[^a-z])(face|eye|brow|eyebrow|eyelash|lash|mouth|lip|cheek|blush|nose|ear|tear|sweat|pupil|iris|eyeball|eyelid|head|chin|jaw|expression|smile|wink|blink)(?:$|[^a-z])/i,
  },
  {
    id: 'outfit',
    re: /(?:^|[^a-z])(cloth|dress|skirt|shirt|coat|jacket|blazer|sweater|cardigan|hoodie|uniform|ribbon|tie|bow|collar|sleeve|sock|stocking|tight|shoe|boot|sandal|hat|cap|beret|glass|glasses|acc|accessory|bag|pouch|weapon|gun|rifle|sword|swim|bikini|frill|lace|belt|button|jewel|brooch|glove|scarf|cape|apron|vest|pant|short|bra|strap|choker|necklace|earring|ring|watch|badge|pin|hairpin|headband|hood|mantle)(?:$|[^a-z])/i,
  },
  {
    id: 'ground',
    re: /(?:^|[^a-z])(floor|ground|sand|beach|wave|water|ripple|road|street|chair|desk|table|bed|sofa|couch|bench|pillow|cushion|carpet|rug|grass|lawn|stone|rock|tile|stage|deck|dock|pool|surf|foam|prop|cup|mug|book|phone|umbrella|parasol|towel|mat|seat|rail|fence)(?:$|[^a-z])/i,
  },
  {
    id: 'bg',
    re: /(?:^|[^a-z])(bg|back|background|sky|cloud|star|moon|sun|mountain|hill|building|city|town|window|curtain|wall|room|ceiling|door|tree|leaf|leaves|forest|flower|sakura|sea|ocean|horizon|sunset|sunrise|night|evening|school|class|cafe|bridge|tower|sign|lamp|lantern|frame|border)(?:$|[^a-z])/i,
  },
  {
    id: 'body',
    re: /(?:^|[^a-z])(body|torso|chest|bust|breast|waist|hip|pelvis|arm|forearm|elbow|wrist|hand|palm|finger|thumb|leg|thigh|knee|calf|ankle|foot|feet|toe|shoulder|neck|skin|upper|lower|spine|clavicle|belly|stomach|navel)(?:$|[^a-z])/i,
  },
];

function matchName(name) {
  if (!name) return null;
  const norm = String(name).replace(/_/g, ' ');
  for (const rule of RULES) {
    if (rule.re.test(norm)) return rule.id;
  }
  return null;
}

export function classifyBone(boneName, ancestorNames = []) {
  const direct = matchName(boneName);
  if (direct) return direct;
  if (Array.isArray(ancestorNames)) {
    for (const anc of ancestorNames) {
      const hit = matchName(anc);
      if (hit) return hit;
    }
  }
  return 'other';
}

export function classifySlot(slotName, boneName = '', ancestorNames = [], blendMode = 0) {
  const direct = matchName(slotName);
  if (direct) return direct;
  // BlendMode.Additive (1) or BlendMode.Screen (3) with no other match -> fx
  if (blendMode === 1 || blendMode === 3) return 'fx';
  const fromBone = classifyBone(boneName, ancestorNames);
  if (fromBone !== 'other') return fromBone;
  return 'other';
}

function buildOrderedMap(buckets) {
  const out = new Map();
  for (const cat of CATEGORIES) {
    const arr = buckets.get(cat.id);
    if (arr && arr.length > 0) out.set(cat.id, arr);
  }
  return out;
}

export function groupBones(boneItems) {
  const buckets = new Map();
  for (const item of boneItems) {
    const id = classifyBone(item.name, item.ancestorNames);
    if (!buckets.has(id)) buckets.set(id, []);
    buckets.get(id).push(item);
  }
  return buildOrderedMap(buckets);
}

export function groupSlots(slotItems) {
  const buckets = new Map();
  for (const item of slotItems) {
    const id = classifySlot(item.name, item.boneName, item.ancestorNames, item.blendMode);
    if (!buckets.has(id)) buckets.set(id, []);
    buckets.get(id).push(item);
  }
  return buildOrderedMap(buckets);
}

const HEAD_PRIORITY = [
  /^head$/i,
  /(?:^|[^a-z])head(?:$|[^a-z])/i,
  /(?:^|[^a-z])face(?:$|[^a-z])/i,
  /(?:^|[^a-z])neck(?:$|[^a-z])/i,
  /(?:^|[^a-z])eye(?:$|[^a-z])/i,
];

export function findHeadBone(bones) {
  if (!Array.isArray(bones) || bones.length === 0) return null;
  for (const re of HEAD_PRIORITY) {
    for (const b of bones) {
      const nm = String(b?.data?.name || '').replace(/_/g, ' ');
      if (re.test(nm)) return b;
    }
  }
  return null;
}
