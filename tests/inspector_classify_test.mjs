import assert from 'node:assert/strict';
import {
  CATEGORIES,
  classifyBone,
  classifySlot,
  groupBones,
  groupSlots,
  findHeadBone,
} from '../renderer/inspector-classify.js';

// 1. CATEGORIES has expected IDs and colors
assert.ok(Array.isArray(CATEGORIES) && CATEGORIES.length === 9);
assert.equal(CATEGORIES[0].id, 'face');
assert.equal(CATEGORIES[CATEGORIES.length - 1].id, 'other');

// 2. Bone classification by direct name and ancestor fallback
assert.equal(classifyBone('Eye_L', ['Head', 'Neck', 'Body']), 'face');
assert.equal(classifyBone('Hair_Back_03', ['Head', 'Neck']), 'hair');
assert.equal(classifyBone('Wing_R_2', ['Body']), 'wing');
assert.equal(classifyBone('Halo_Root', ['Head']), 'wing');
assert.equal(classifyBone('Ribbon_01', ['Chest', 'Body']), 'outfit');
assert.equal(classifyBone('BG_Sky_Cloud', ['root']), 'bg');
assert.equal(classifyBone('Wave_02', ['BG']), 'ground');
assert.equal(classifyBone('Light_Flare_1', ['root']), 'fx');
assert.equal(classifyBone('bone_07', ['Hair_Front', 'Head']), 'hair');
assert.equal(classifyBone('mystery_node', ['root']), 'other');

// 3. Slot classification (direct name, additive blend fallback, bone fallback)
assert.equal(classifySlot('Mouth_Smile', 'Head', ['Neck'], 0), 'face');
assert.equal(classifySlot('Skirt_Frill', 'Hip', ['Body'], 0), 'outfit');
assert.equal(classifySlot('unknown_glow_01', 'root', [], 1), 'fx'); // blendMode 1 = Additive
assert.equal(classifySlot('part_12', 'Hair_Side_L', ['Head'], 0), 'hair');
assert.equal(classifySlot('unmatched_99', 'root', [], 0), 'other');

// 4. Grouping preserves CATEGORIES order and omits empty groups
const groupedB = groupBones([
  { key: 'char:root', name: 'root', ancestorNames: [], spineTag: 'char' },
  { key: 'char:Hair_1', name: 'Hair_1', ancestorNames: ['Head'], spineTag: 'char' },
  { key: 'char:Eye_R', name: 'Eye_R', ancestorNames: ['Head'], spineTag: 'char' },
]);
assert.deepEqual([...groupedB.keys()], ['face', 'hair', 'other']);
assert.equal(groupedB.get('face').length, 1);

const groupedS = groupSlots([
  { key: 'char:s1', name: 'Wing_L', boneName: 'Body', ancestorNames: [], blendMode: 0, spineTag: 'char' },
  { key: 'bg:s2', name: 'Sky_Grad', boneName: 'root', ancestorNames: [], blendMode: 0, spineTag: 'bg' },
]);
assert.deepEqual([...groupedS.keys()], ['wing', 'bg']);

// 5. findHeadBone prefers exact Head/Face bones over child eye/hair bones
const bones = [
  { data: { name: 'root' }, worldX: 0, worldY: 0 },
  { data: { name: 'Eye_L' }, worldX: 10, worldY: 500 },
  { data: { name: 'Head' }, worldX: 0, worldY: 480 },
  { data: { name: 'Hair_Back' }, worldX: 0, worldY: 460 },
];
assert.equal(findHeadBone(bones)?.data.name, 'Head');
assert.equal(findHeadBone([{ data: { name: 'root' } }]), null);

console.log('inspector_classify_test: PASS');
