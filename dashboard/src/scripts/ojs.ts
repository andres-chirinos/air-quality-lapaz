/**
 * Genuine Observable JS runtime helper (`@observablehq/runtime`, `@observablehq/inspector`,
 * `@observablehq/stdlib`, `@observablehq/plot`, `@observablehq/inputs`, `d3`, `d3-geo`).
 * Powers reactive responsive-width cells across all charts and interactive views.
 */

import { Runtime } from '@observablehq/runtime';
import { Inspector } from '@observablehq/inspector';
import { Library } from '@observablehq/stdlib';
import * as Plot from '@observablehq/plot';
import * as Inputs from '@observablehq/inputs';
import * as d3 from 'd3';
import * as d3Geo from 'd3-geo';

export { Runtime, Inspector, Library, Plot, Inputs, d3, d3Geo };

export interface ReactiveChartHandle {
  update: (renderFn: (width: number) => Element | null) => void;
  dispose: () => void;
}

/**
 * Mounts an Observable Runtime module bound to a container's responsive width via
 * `Library.Generators.observe` + `ResizeObserver`, rendering output via `Inspector.into`.
 */
export function mountObservableChart(
  container: HTMLElement,
  initialRenderFn: (width: number) => Element | null
): ReactiveChartHandle {
  const stdlib = new Library();
  const runtime = new Runtime(stdlib);
  const main = runtime.module();

  let currentRender = initialRenderFn;

  // Define a genuine reactive Observable generator cell tracking container width
  main.variable().define('width', ['Generators'], (Generators: typeof stdlib.Generators) =>
    Generators.observe((notify: (value: number) => void) => {
      let last = 0;
      const emit = () => {
        const w = Math.max(260, Math.floor(container.getBoundingClientRect().width || container.clientWidth || 640));
        if (Math.abs(w - last) >= 4) {
          last = w;
          notify(w);
        }
      };
      const ro = new ResizeObserver(() => emit());
      ro.observe(container);
      emit();
      return () => ro.disconnect();
    })
  );

  main.variable().define('renderFn', [], () => currentRender);

  container.innerHTML = '';
  const slot = document.createElement('div');
  container.appendChild(slot);

  main.variable(new Inspector(slot)).define(
    'view',
    ['width', 'renderFn'],
    (width: number, renderFn: (w: number) => Element | null) => {
      const node = renderFn(width);
      return node ?? document.createElement('div');
    }
  );

  return {
    update(nextRenderFn: (width: number) => Element | null) {
      currentRender = nextRenderFn;
      main.redefine('renderFn', [], () => currentRender);
    },
    dispose() {
      runtime.dispose();
    },
  };
}
