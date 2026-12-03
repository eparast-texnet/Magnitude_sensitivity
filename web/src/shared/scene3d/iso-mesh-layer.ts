// A lit triangle mesh for deck.gl: one isosurface, one colour, smooth normals.
//
// deck.gl's SimpleMeshLayer would do this too, but its package brings glTF and
// texture-compression code (and their npm advisories) that this page never uses.
// This layer follows the pattern of deck.gl's own BitmapLayer: non-instanced,
// positions in 64-bit (split into high and low parts by deck.gl), indexed triangles.
//
// Use or modification of this software must cite this repository.
// See LICENSE and CITATION.cff.

import { Layer, phongMaterial, picking, project32 } from "@deck.gl/core";
import type { DefaultProps, LayerProps, UpdateParameters } from "@deck.gl/core";
import { Model } from "@luma.gl/engine";
import type { MeshBuffers } from "./geometry";

const uniformBlock = /* glsl */ `\
layout(std140) uniform isoMeshUniforms {
  vec4 color;
} isoMesh;
`;

const isoMeshUniforms = {
  name: "isoMesh",
  vs: uniformBlock,
  fs: uniformBlock,
  uniformTypes: { color: "vec4<f32>" }
} as const;

const vs = /* glsl */ `\
#version 300 es
#define SHADER_NAME iso-mesh-layer-vertex-shader

in vec3 positions;
in vec3 positions64Low;
in vec3 normals;

out vec3 vNormal;
out vec3 vPosition;
out vec3 vCamera;
out vec4 vColor;

void main(void) {
  geometry.worldPosition = positions;
  // One picking colour for the whole surface: it reads back as object index 0.
  geometry.pickingColor = vec3(1.0, 0.0, 0.0);
  gl_Position = project_position_to_clipspace(positions, positions64Low, vec3(0.0), geometry.position);
  DECKGL_FILTER_GL_POSITION(gl_Position, geometry);
  vPosition = geometry.position.xyz;
  // deck.gl's projection uniforms are not visible to the fragment shader: hand the camera over.
  vCamera = project.cameraPosition;
  vNormal = project_normal(normals);
  geometry.normal = vNormal;
  vColor = vec4(isoMesh.color.rgb, isoMesh.color.a * layer.opacity);
  DECKGL_FILTER_COLOR(vColor, geometry);
}
`;

const fs = /* glsl */ `\
#version 300 es
#define SHADER_NAME iso-mesh-layer-fragment-shader
precision highp float;

in vec3 vNormal;
in vec3 vPosition;
in vec3 vCamera;
in vec4 vColor;

out vec4 fragColor;

void main(void) {
  // Light both sides: turn the normal toward the camera.
  vec3 normal = normalize(vNormal);
  if (dot(normal, vCamera - vPosition) < 0.0) {
    normal = -normal;
  }
  vec3 lit = lighting_getLightColor(vColor.rgb, vCamera, vPosition, normal);
  fragColor = vec4(lit, vColor.a);
  geometry.uv = vec2(0.0);
  DECKGL_FILTER_COLOR(fragColor, geometry);
}
`;

export type IsoMeshLayerProps = {
  /** Positions (lon/lat/metres or cartesian), smooth normals and triangle indices. */
  mesh: MeshBuffers;
  /** RGBA, each from 0 to 1. */
  color?: [number, number, number, number];
  material?: boolean | Record<string, unknown>;
} & LayerProps;

const defaultProps: DefaultProps<IsoMeshLayerProps> = {
  mesh: { type: "object", value: { positions: new Float64Array(0), normals: new Float32Array(0), indices: new Uint32Array(0) }, compare: false },
  color: { type: "array", value: [0.2, 0.4, 0.8, 1], compare: true },
  material: true
};

export class IsoMeshLayer extends Layer<IsoMeshLayerProps> {
  static layerName = "IsoMeshLayer";
  static defaultProps = defaultProps;

  // deck.gl makes a new layer object on every update and hands the state over, so the
  // attribute callbacks read the mesh from the state, not from `this.props` of the first object.
  declare state: { model?: Model; mesh: MeshBuffers };

  getShaders() {
    return super.getShaders({ vs, fs, modules: [project32, phongMaterial, picking, isoMeshUniforms] });
  }

  initializeState(): void {
    const noAlloc = true;
    this.getAttributeManager()!.add({
      indices: {
        size: 1,
        isIndexed: true,
        update: (attribute: { value: unknown }) => { attribute.value = this.state.mesh.indices; },
        noAlloc
      },
      positions: {
        size: 3,
        type: "float64",
        fp64: this.use64bitPositions(),
        update: (attribute: { value: unknown }) => { attribute.value = this.state.mesh.positions; },
        noAlloc
      },
      normals: {
        size: 3,
        update: (attribute: { value: unknown }) => { attribute.value = this.state.mesh.normals; },
        noAlloc
      }
    });
  }

  updateState(params: UpdateParameters<this>): void {
    super.updateState(params);
    const { props, oldProps, changeFlags } = params;
    if (changeFlags.extensionsChanged || !this.state.model) {
      this.state.model?.destroy();
      this.setState({ model: this._getModel() });
      this.getAttributeManager()!.invalidateAll();
    }
    if (props.mesh !== oldProps.mesh || this.state.mesh !== props.mesh) {
      this.setState({ mesh: props.mesh });
      this.getAttributeManager()!.invalidateAll();
    }
    this.state.model?.setVertexCount(props.mesh.indices.length);
  }

  finalizeState(context: Parameters<Layer["finalizeState"]>[0]): void {
    super.finalizeState(context);
    this.state.model?.destroy();
  }

  draw(): void {
    const { model } = this.state;
    if (!model || !this.state.mesh || !this.state.mesh.indices.length) return;
    model.shaderInputs.setProps({ isoMesh: { color: this.props.color } });
    model.draw(this.context.renderPass);
  }

  _getModel(): Model {
    return new Model(this.context.device, {
      ...this.getShaders(),
      id: this.props.id,
      bufferLayout: this.getAttributeManager()!.getBufferLayouts(),
      topology: "triangle-list",
      isInstanced: false
    });
  }
}
