// glTF-Transform support for EPIC_lightmap_textures (UE glTF exporter, bExportLightmaps), so that compression
// keeps the lightmaps: without it the extension is dropped and its textures are pruned as unused.
// Root: extensions.EPIC_lightmap_textures.lightmaps[] = { name, texture: { index, texCoord }, lightmapScale,
// lightmapAdd, coordinateScaleBias }; node: extensions.EPIC_lightmap_textures = { lightmap: i }.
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
    });
  }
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
