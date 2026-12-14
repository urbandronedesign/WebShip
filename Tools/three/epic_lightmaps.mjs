// glTF-Transform support for EPIC_lightmap_textures (UE glTF exporter, bExportLightmaps), so that compression
// keeps the lightmaps: without it the extension is dropped and its textures are pruned as unused.
// Root: extensions.EPIC_lightmap_textures.lightmaps[] = { name, texture: { index, texCoord }, lightmapScale,
// lightmapAdd, coordinateScaleBias, lightmapScale1?, lightmapAdd1? }; node: extensions.EPIC_lightmap_textures =
// { lightmap: i }. lightmapScale1 / lightmapAdd1 (coefficient 1, the directional SH) are WebShip's own addition
// (webship/gltf_scene.py add_directional_lightmaps): carried through when present, never invented.
// webshipSunMask (X1, cycles_lightmaps.mjs): { index, texCoord } of the atlas' sun visibility mask, carried as a second
// texture edge (linear, R) so compression keeps and encodes it (texture_policy.mjs class sunmask); never invented.
// The texture edge declares RGBA, linear (no isColor): UE's HQ lightmap keeps log-luminance in alpha, so KTX2
// encoding must keep alpha and must not use sRGB.
import { Extension, ExtensionProperty, PropertyType, TextureChannel, TextureInfo } from '@gltf-transform/core';

export const EPIC_LIGHTMAP_TEXTURES = 'EPIC_lightmap_textures';
const { R, G, B, A } = TextureChannel;

export class EpicLightmap extends ExtensionProperty {
  static EXTENSION_NAME = EPIC_LIGHTMAP_TEXTURES;
  init() {
    this.extensionName = EPIC_LIGHTMAP_TEXTURES;
    this.propertyType = 'EpicLightmap';
    this.parentTypes = [PropertyType.NODE];
  }
  getDefaults() {
    return Object.assign(super.getDefaults(), {
      lightmapTexture: null,
      lightmapTextureInfo: new TextureInfo(this.graph, 'lightmapTextureInfo'),
      lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0], coordinateScaleBias: [1, 1, 0, 0],
      lightmapScale1: null, lightmapAdd1: null,
      sunMaskTexture: null, sunMaskTextureInfo: new TextureInfo(this.graph, 'sunMaskTextureInfo'),
    });
  }
  getSunMask() { return this.getRef('sunMaskTexture'); }
  getSunMaskInfo() { return this.getRef('sunMaskTexture') ? this.getRef('sunMaskTextureInfo') : null; }
  setSunMask(t) { return this.setRef('sunMaskTexture', t, { channels: R }); }
  getTexture() { return this.getRef('lightmapTexture'); }
  getTextureInfo() { return this.getRef('lightmapTexture') ? this.getRef('lightmapTextureInfo') : null; }
  setTexture(t) { return this.setRef('lightmapTexture', t, { channels: R | G | B | A }); }
}

export class EpicLightmapTextures extends Extension {
  static EXTENSION_NAME = EPIC_LIGHTMAP_TEXTURES;
  extensionName = EPIC_LIGHTMAP_TEXTURES;

  read(context) {
    const json = context.jsonDoc.json;
    const root = json.extensions && json.extensions[EPIC_LIGHTMAP_TEXTURES];
    if (!root) return this;
    const defs = (root.lightmaps || []).map(l => {
      const p = new EpicLightmap(this.document.getGraph(), l.name || '');
      // context.textures is indexed by IMAGE (a glTF-Transform Texture = a glTF image): go through textures[].source
      const texDef = json.textures[l.texture.index];
      const source = texDef.extensions && texDef.extensions.KHR_texture_basisu
        ? texDef.extensions.KHR_texture_basisu.source : texDef.source;
      p.setTexture(context.textures[source]);
      context.setTextureInfo(p.getTextureInfo(), l.texture);
      p.set('lightmapScale', l.lightmapScale);
      p.set('lightmapAdd', l.lightmapAdd);
      p.set('coordinateScaleBias', l.coordinateScaleBias);
      if (Array.isArray(l.lightmapScale1) && Array.isArray(l.lightmapAdd1)) {
        p.set('lightmapScale1', l.lightmapScale1);
        p.set('lightmapAdd1', l.lightmapAdd1);
      }
      if (l.webshipSunMask && json.textures[l.webshipSunMask.index]) {
        const md = json.textures[l.webshipSunMask.index];
        const ms = md.extensions && md.extensions.KHR_texture_basisu ? md.extensions.KHR_texture_basisu.source : md.source;
        p.setSunMask(context.textures[ms]);
        context.setTextureInfo(p.getSunMaskInfo(), l.webshipSunMask);
      }
      return p;
    });
    (json.nodes || []).forEach((nodeDef, i) => {
      const e = nodeDef.extensions && nodeDef.extensions[EPIC_LIGHTMAP_TEXTURES];
      if (e && defs[e.lightmap]) context.nodes[i].setExtension(EPIC_LIGHTMAP_TEXTURES, defs[e.lightmap]);
    });
    return this;
  }

  write(context) {
    const json = context.jsonDoc.json;
    const list = [], index = new Map();
    for (const node of this.document.getRoot().listNodes()) {
      const lm = node.getExtension(EPIC_LIGHTMAP_TEXTURES);
      if (!lm || !lm.getTexture()) continue;
      if (!index.has(lm)) {
        index.set(lm, list.length);
        const def = {
          texture: context.createTextureInfoDef(lm.getTexture(), lm.getTextureInfo()),
          lightmapScale: lm.get('lightmapScale'), lightmapAdd: lm.get('lightmapAdd'),
          coordinateScaleBias: lm.get('coordinateScaleBias'),
        };
        if (lm.get('lightmapScale1') && lm.get('lightmapAdd1')) {
          def.lightmapScale1 = lm.get('lightmapScale1');
          def.lightmapAdd1 = lm.get('lightmapAdd1');
        }
        if (lm.getSunMask()) def.webshipSunMask = context.createTextureInfoDef(lm.getSunMask(), lm.getSunMaskInfo());
        if (lm.getName()) def.name = lm.getName();
        list.push(def);
      }
      const nodeDef = json.nodes[context.nodeIndexMap.get(node)];
      nodeDef.extensions = nodeDef.extensions || {};
      nodeDef.extensions[EPIC_LIGHTMAP_TEXTURES] = { lightmap: index.get(lm) };
    }
    if (list.length) {
      json.extensions = json.extensions || {};
      json.extensions[EPIC_LIGHTMAP_TEXTURES] = { lightmaps: list };
    }
    return this;
  }
}
