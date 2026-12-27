/// <reference types="astro/client" />

declare module '*.geojson?raw' {
  const raw: string;
  export default raw;
}

declare module '@observablehq/runtime' {
  export interface ObservableVariable {
    define(
      name: string | null,
      inputs?: string[],
      definition?: (...args: any[]) => unknown
    ): ObservableVariable;
  }

  export interface ObservableModule {
    variable(observer?: unknown): ObservableVariable;
    redefine(
      name: string,
      inputs?: string[],
      definition?: (...args: any[]) => unknown
    ): ObservableVariable;
  }

  export class Runtime {
    constructor(builtins?: unknown, global?: (name: string) => unknown);
    module(define?: unknown, observer?: unknown): ObservableModule;
    dispose(): void;
  }
}

declare module '@observablehq/inspector' {
  export class Inspector {
    constructor(node: Element);
    static into(container: Element | string): () => Inspector;
    pending(): void;
    fulfilled(value: unknown, name?: string): void;
    rejected(error: unknown, name?: string): void;
  }
}

declare module '@observablehq/stdlib' {
  export interface ObservableGenerators {
    observe<T>(
      initialize: (notify: (value: T) => void) => (() => void) | void
    ): AsyncGenerator<T, void, unknown>;
  }

  export class Library {
    Generators: ObservableGenerators;
    constructor(resolve?: (name: string) => Promise<string>);
  }
}

declare module '@observablehq/inputs' {
  export interface RadioOptions<T> {
    label?: string;
    value?: T;
    format?: (value: T) => string;
    disabled?: boolean;
  }

  export function radio<T extends string>(
    values: readonly T[],
    options?: RadioOptions<T>
  ): HTMLFormElement & { value: T };
}

declare module 'd3' {
  export interface Selection<GElement extends Element = Element> {
    attr(name: string, value: string | number | boolean | null): this;
    text(value: string | number): this;
    append<K extends keyof SVGElementTagNameMap>(name: K): Selection<SVGElementTagNameMap[K]>;
    append(name: string): Selection<Element>;
    on<E extends Event = Event>(typenames: string, listener: (event: E) => void): this;
    node(): GElement | null;
  }

  export function create<K extends keyof SVGElementTagNameMap>(
    name: K
  ): Selection<SVGElementTagNameMap[K]>;
  export function create(name: string): Selection<Element>;
}

declare module 'd3-geo' {
  export interface GeoPermissibleObjects {
    type: string;
    [key: string]: unknown;
  }

  export interface GeoProjection {
    (point: [number, number]): [number, number] | null;
    fitExtent(extent: [[number, number], [number, number]], object: GeoPermissibleObjects): this;
  }

  export interface GeoPath {
    (object: GeoPermissibleObjects): string | null;
    centroid(object: GeoPermissibleObjects): [number, number];
  }

  export function geoMercator(): GeoProjection;
  export function geoPath(projection?: GeoProjection): GeoPath;
}
