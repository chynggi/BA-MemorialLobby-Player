import { MeshAttachment, RegionAttachment } from '@esotericsoftware/spine-pixi-v8';

// Renders Spine bone skeletons and Mesh/Region wireframes onto a transparent 2D
// canvas layered over the Pixi viewport so overlays stay crisp and unaffected by
// Pixi post-processing, tone mapping, or the dim-image alpha toggle.
export class InspectorOverlay {
  constructor(parentEl) {
    this.canvas = document.createElement('canvas');
    this.canvas.id = 'inspectorOverlay';
    this.canvas.className = 'insp-overlay';
    parentEl.appendChild(this.canvas);
    this.ctx = this.canvas.getContext('2d');
    this.dpr = 1;
    this.width = 0;
    this.height = 0;
    // Reusable scratch buffer for computeWorldVertices to avoid per-frame allocations
    this._verts = new Float32Array(2048);
  }

  resize(width, height) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.floor(width));
    const h = Math.max(1, Math.floor(height));
    if (w === this.width && h === this.height && dpr === this.dpr) return;
    this.width = w;
    this.height = h;
    this.dpr = dpr;
    this.canvas.width = Math.floor(w * dpr);
    this.canvas.height = Math.floor(h * dpr);
    this.canvas.style.width = `${w}px`;
    this.canvas.style.height = `${h}px`;
  }

  clear() {
    if (!this.ctx) return;
    this.ctx.setTransform(1, 0, 0, 1, 0, 0);
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  _ensureVerts(n) {
    if (this._verts.length < n) {
      this._verts = new Float32Array(Math.max(n, this._verts.length * 2));
    }
    return this._verts;
  }

  // In spine-pixi-v8, Skeleton.yDown is true, so skeleton worldX/worldY are already
  // in Pixi y-down local space and map directly through spine.worldTransform.
  _project(wt, sx, sy) {
    return [
      wt.a * sx + wt.c * sy + wt.tx,
      wt.b * sx + wt.d * sy + wt.ty,
    ];
  }

  draw({ spines, visibleBoneKeys, boneColorByKey, highlightedBoneKey, showMesh, hiddenSlotKeys }) {
    const ctx = this.ctx;
    if (!ctx) return;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, this.width, this.height);

    const hasBones = (visibleBoneKeys && visibleBoneKeys.size > 0) || !!highlightedBoneKey;
    if (!hasBones && !showMesh) return;

    for (const entry of spines) {
      const sp = entry.spine;
      if (!sp || !sp.visible || !sp.skeleton) continue;
      const wt = sp.worldTransform;
      if (!wt) continue;
      const skel = sp.skeleton;

      if (showMesh) {
        this._drawMeshes(ctx, skel, wt, entry.tag, hiddenSlotKeys);
      }
      if (hasBones) {
        this._drawBones(ctx, skel, wt, entry.tag, visibleBoneKeys, boneColorByKey, highlightedBoneKey);
      }
    }
  }

  _drawMeshes(ctx, skel, wt, tag, hiddenSlotKeys) {
    ctx.save();
    ctx.lineWidth = 1;
    ctx.strokeStyle = 'rgba(110, 231, 255, 0.45)';
    ctx.beginPath();

    for (const slot of skel.drawOrder) {
      const key = `${tag}:${slot.data.name}`;
      if (hiddenSlotKeys?.has(key)) continue;
      if (slot.color.a <= 0.001) continue;
      const att = slot.getAttachment();
      if (!att) continue;

      if (att instanceof MeshAttachment) {
        const len = att.worldVerticesLength;
        const verts = this._ensureVerts(len);
        att.computeWorldVertices(slot, 0, len, verts, 0, 2);
        const tris = att.triangles;
        for (let i = 0; i < tris.length; i += 3) {
          const i0 = tris[i] * 2;
          const i1 = tris[i + 1] * 2;
          const i2 = tris[i + 2] * 2;
          const [x0, y0] = this._project(wt, verts[i0], verts[i0 + 1]);
          const [x1, y1] = this._project(wt, verts[i1], verts[i1 + 1]);
          const [x2, y2] = this._project(wt, verts[i2], verts[i2 + 1]);
          ctx.moveTo(x0, y0);
          ctx.lineTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.lineTo(x0, y0);
        }
      } else if (att instanceof RegionAttachment) {
        const verts = this._ensureVerts(8);
        att.computeWorldVertices(slot, verts, 0, 2);
        const [x0, y0] = this._project(wt, verts[0], verts[1]);
        const [x1, y1] = this._project(wt, verts[2], verts[3]);
        const [x2, y2] = this._project(wt, verts[4], verts[5]);
        const [x3, y3] = this._project(wt, verts[6], verts[7]);
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.lineTo(x3, y3);
        ctx.lineTo(x0, y0);
      }
    }
    ctx.stroke();
    ctx.restore();
  }

  _drawBones(ctx, skel, wt, tag, visibleBoneKeys, boneColorByKey, highlightedBoneKey) {
    ctx.save();
    let hlInfo = null;

    for (const bone of skel.bones) {
      const key = `${tag}:${bone.data.name}`;
      const isHl = key === highlightedBoneKey;
      if (!isHl && !visibleBoneKeys?.has(key)) continue;

      const [x, y] = this._project(wt, bone.worldX, bone.worldY);
      const color = isHl ? '#00f5ff' : (boneColorByKey?.get(key) || '#ffd166');

      ctx.strokeStyle = color;
      ctx.lineWidth = isHl ? 2.5 : 1.3;
      if (bone.parent) {
        const [px, py] = this._project(wt, bone.parent.worldX, bone.parent.worldY);
        ctx.beginPath();
        ctx.moveTo(px, py);
        ctx.lineTo(x, y);
        ctx.stroke();
      }
      if (bone.data.length > 0) {
        const tipX = bone.data.length * bone.a + bone.worldX;
        const tipY = bone.data.length * bone.c + bone.worldY;
        const [tx, ty] = this._project(wt, tipX, tipY);
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(tx, ty);
        ctx.stroke();
      }

      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x, y, isHl ? 4.5 : 2.3, 0, Math.PI * 2);
      ctx.fill();

      if (isHl) hlInfo = { x, y, name: bone.data.name };
    }

    if (hlInfo) {
      ctx.font = '12px "Segoe UI", system-ui, sans-serif';
      const padX = 6;
      const tw = ctx.measureText(hlInfo.name).width;
      const bx = hlInfo.x + 8;
      const by = hlInfo.y - 20;
      ctx.fillStyle = 'rgba(15, 18, 24, 0.88)';
      ctx.strokeStyle = '#00f5ff';
      ctx.lineWidth = 1;
      ctx.fillRect(bx, by, tw + padX * 2, 20);
      ctx.strokeRect(bx, by, tw + padX * 2, 20);
      ctx.fillStyle = '#e6fbff';
      ctx.fillText(hlInfo.name, bx + padX, by + 14);
    }

    ctx.restore();
  }

  destroy() {
    try { this.canvas.remove(); } catch {}
  }
}
