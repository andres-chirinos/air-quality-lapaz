/**
 * Modern Web Guidance UI helpers & Spanish formatters for Aire Bolivia.
 * - Responsive ResizeObserver + popover="auto" navbar
 * - Native <dialog closedby="any"> + guarded fallbacks & Ctrl/Cmd+K search
 * - Accessible focusgroup="tablist nomemory" + hidden="until-found" tabs
 * - Invoker-command sortable tables (guarded against double-sort in Chrome 135+)
 */

export const ICA_PALETTE: Record<
  string,
  { fill: string; soft: string; ink: string; labelOnFill: string; label: string; shortLabel: string; range: string }
> = {
  '1': {
    fill: '#4F7A65',
    soft: '#EDF3F0',
    ink: '#315443',
    labelOnFill: '#FFFFFF',
    label: 'Buena',
    shortLabel: 'Buena',
    range: '0–50',
  },
  '2': {
    fill: '#A68F32',
    soft: '#F7F4E4',
    ink: '#665717',
    labelOnFill: '#1B2024',
    label: 'Moderada',
    shortLabel: 'Moderada',
    range: '51–100',
  },
  '3': {
    fill: '#C27D2C',
    soft: '#FBF4EA',
    ink: '#7D4C12',
    labelOnFill: '#1B2024',
    label: 'Dañina a grupos sensibles',
    shortLabel: 'Sensible',
    range: '101–150',
  },
  '4': {
    fill: '#B84A39',
    soft: '#F9ECEA',
    ink: '#8F3325',
    labelOnFill: '#FFFFFF',
    label: 'Dañina a la salud',
    shortLabel: 'Dañina',
    range: '151–200',
  },
  '5': {
    fill: '#7A4E73',
    soft: '#F4EEF3',
    ink: '#5C3756',
    labelOnFill: '#FFFFFF',
    label: 'Muy dañina',
    shortLabel: 'Alta',
    range: '201–300',
  },
  '6': {
    fill: '#6E2233',
    soft: '#F5EAED',
    ink: '#5A1927',
    labelOnFill: '#FFFFFF',
    label: 'Peligrosa',
    shortLabel: 'Peligrosa',
    range: '301–500',
  },
};

export function classifyIcaLevel(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '0';
  if (value <= 50) return '1';
  if (value <= 100) return '2';
  if (value <= 150) return '3';
  if (value <= 200) return '4';
  if (value <= 300) return '5';
  return '6';
}

export function getBasePath(): string {
  const raw = document.body?.dataset?.base || '/';
  return raw.endsWith('/') ? raw : `${raw}/`;
}

export function resolveUrl(relPath: string): string {
  const base = getBasePath();
  const clean = relPath.replace(/^\/+/, '');
  return `${base}${clean}`;
}

export function resolveDataUrl(file: string): string {
  return resolveUrl(`data/${file.replace(/^\/+/, '')}`);
}

const intFmt = new Intl.NumberFormat('es-BO', { maximumFractionDigits: 0 });
const decFmt = new Intl.NumberFormat('es-BO', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const pctFmt = new Intl.NumberFormat('es-BO', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export function fmtInt(n: number): string {
  return intFmt.format(Math.round(n));
}

export function fmtDec(n: number): string {
  return decFmt.format(n);
}

export function fmtPct(n: number): string {
  return `${pctFmt.format(n)} %`;
}

export function escapeHtml(text: string): string {
  return text
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function renderIcaBadgeHtml(levelCode: string, customLabel?: string): string {
  const meta = ICA_PALETTE[levelCode];
  if (!meta) return `<span class="ica-badge">Sin dato</span>`;
  const text = customLabel || meta.label;
  return `<span class="ica-badge ica-level-${escapeHtml(levelCode)}"><span class="ica-dot" aria-hidden="true"></span>${escapeHtml(text)}</span>`;
}

export function normalizeText(str: string): string {
  return str
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();
}

export function showEditorialError(
  message: string,
  options?: { target?: HTMLElement | null; clearLoadingIds?: string[] }
): void {
  const mainEl = options?.target || document.querySelector<HTMLElement>('main');
  if (mainEl) {
    let notice = mainEl.querySelector<HTMLElement>('.editorial-notice[data-error-banner="true"]');
    if (!notice) {
      notice = document.createElement('div');
      notice.className = 'editorial-notice';
      notice.setAttribute('role', 'alert');
      notice.setAttribute('data-error-banner', 'true');
      notice.style.marginBlockEnd = '1.25rem';
      const header = mainEl.querySelector('.page-header');
      if (header && header.parentElement === mainEl) {
        header.insertAdjacentElement('afterend', notice);
      } else {
        mainEl.prepend(notice);
      }
    }
    notice.innerHTML = `<strong>Aviso.</strong> ${escapeHtml(message)}`;
  }

  for (const id of options?.clearLoadingIds || []) {
    const node = document.getElementById(id);
    if (node) node.textContent = 'No disponible';
  }
}

/**
 * Responsive site navigation following Modern Web Guidance `navbar`:
 * Measures natural inline width via ResizeObserver; uses popover="auto" only when collapsed.
 */
export function initResponsiveNavbar(): void {
  const header = document.querySelector<HTMLElement>('.site-header');
  const inner = header?.querySelector<HTMLElement>('.header-inner');
  const menu = header?.querySelector<HTMLElement>('#site-menu');
  if (!header || !inner || !menu) return;

  let lastWidth = 0;

  const measure = () => {
    const currentWidth = header.clientWidth;
    const isCurrentlyWide = header.classList.contains('is-wide');
    if (!isCurrentlyWide && currentWidth <= lastWidth && lastWidth > 0) {
      return;
    }
    lastWidth = currentWidth;

    const wasOpen =
      menu.hasAttribute('popover') &&
      typeof menu.matches === 'function' &&
      (() => {
        try {
          return menu.matches(':popover-open');
        } catch {
          return false;
        }
      })();

    header.classList.add('is-measuring');
    header.classList.add('is-wide');
    menu.removeAttribute('popover');

    const fitsInline = inner.scrollWidth <= inner.clientWidth + 1;

    if (!fitsInline) {
      header.classList.remove('is-wide');
      menu.setAttribute('popover', 'auto');
      if (wasOpen && typeof (menu as HTMLElement & { showPopover?: () => void }).showPopover === 'function') {
        try {
          (menu as HTMLElement & { showPopover: () => void }).showPopover();
        } catch {
          // ignore if already open or unsupported
        }
      }
    }

    requestAnimationFrame(() => {
      header.classList.remove('is-measuring');
    });
  };

  const ro = new ResizeObserver(() => measure());
  ro.observe(header);
  ro.observe(menu);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => {
      lastWidth = 0;
      measure();
    });
  }
  measure();
}

/**
 * Native <dialog closedby="any"> + guarded invoker command & backdrop fallbacks
 * + offline search index binding + Ctrl+K / Cmd+K shortcut.
 */
export function initSearchDialog(): void {
  const dialog = document.getElementById('buscar-dialog') as HTMLDialogElement | null;
  if (!dialog) return;

  const supportsInvoker = 'commandForElement' in HTMLButtonElement.prototype;
  const supportsClosedBy = 'closedBy' in HTMLDialogElement.prototype;

  // Guarded fallback for command="show-modal" / command="close"
  if (!supportsInvoker) {
    document.querySelectorAll<HTMLButtonElement>('[commandfor="buscar-dialog"]').forEach((btn) => {
      const cmd = btn.getAttribute('command');
      btn.addEventListener('click', () => {
        if (cmd === 'show-modal' && !dialog.open) {
          dialog.showModal();
        } else if (cmd === 'close' && dialog.open) {
          dialog.close();
        }
      });
    });
  }

  // Guarded fallback for closedby="any" light dismiss
  if (!supportsClosedBy) {
    dialog.addEventListener('click', (event) => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      const inside =
        event.clientX >= rect.left &&
        event.clientX <= rect.right &&
        event.clientY >= rect.top &&
        event.clientY <= rect.bottom;
      if (!inside) dialog.close();
    });
  }

  const input = dialog.querySelector<HTMLInputElement>('#buscar-input');
  const resultsEl = dialog.querySelector<HTMLUListElement>('#buscar-results');
  const statusEl = dialog.querySelector<HTMLElement>('#buscar-status');

  interface SearchItem {
    tipo: string;
    titulo: string;
    detalle: string;
    href: string;
  }

  let items: SearchItem[] | null = null;
  let loadingPromise: Promise<SearchItem[]> | null = null;

  const loadIndex = async (): Promise<SearchItem[]> => {
    if (items) return items;
    if (!loadingPromise) {
      loadingPromise = fetch(resolveDataUrl('search-index.json'))
        .then((res) => {
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          return res.json();
        })
        .then((data: unknown) => {
          if (!Array.isArray(data)) throw new Error('Índice de búsqueda inválido');
          items = data as SearchItem[];
          return items;
        })
        .catch((err) => {
          loadingPromise = null;
          throw err;
        });
    }
    return loadingPromise;
  };

  const showLoadError = () => {
    if (resultsEl) resultsEl.innerHTML = '';
    if (statusEl) {
      statusEl.textContent = 'No se pudo cargar el índice de búsqueda. Intente nuevamente.';
    }
  };

  const renderMatches = (list: SearchItem[], query: string) => {
    if (!resultsEl || !statusEl) return;
    const norm = normalizeText(query.trim());
    const matches = norm
      ? list.filter(
          (item) =>
            normalizeText(item.titulo).includes(norm) ||
            normalizeText(item.detalle).includes(norm) ||
            normalizeText(item.tipo).includes(norm)
        )
      : list.slice(0, 12);

    if (matches.length === 0) {
      resultsEl.innerHTML = '';
      statusEl.textContent = 'Sin coincidencias para la búsqueda actual.';
      return;
    }

    statusEl.textContent = norm
      ? `${matches.length} ${matches.length === 1 ? 'resultado' : 'resultados'}`
      : `Mostrando ${matches.length} de ${list.length} destinos disponibles`;

    resultsEl.innerHTML = matches
      .slice(0, 20)
      .map(
        (item) => `
          <li>
            <a class="search-result-link" href="${escapeHtml(resolveUrl(item.href))}">
              <span class="search-result-top">
                <span class="search-result-title">${escapeHtml(item.titulo)}</span>
                <span class="search-result-type">${escapeHtml(item.tipo)}</span>
              </span>
              <span class="search-result-detail">${escapeHtml(item.detalle)}</span>
            </a>
          </li>
        `
      )
      .join('');
  };

  const onOpen = async () => {
    try {
      const list = await loadIndex();
      renderMatches(list, input?.value || '');
    } catch {
      showLoadError();
    }
    requestAnimationFrame(() => input?.focus());
  };

  // Detect dialog open via MutationObserver so both native command="show-modal" and JS showModal() work
  const mo = new MutationObserver(() => {
    if (dialog.open) {
      onOpen();
    }
  });
  mo.observe(dialog, { attributes: true, attributeFilter: ['open'] });

  input?.addEventListener('input', async () => {
    try {
      const list = await loadIndex();
      renderMatches(list, input.value);
    } catch {
      showLoadError();
    }
  });

  input?.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && dialog.open) {
      event.preventDefault();
      dialog.close();
    }
  });

  // Global Cmd+K / Ctrl+K shortcut
  window.addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      if (dialog.open) {
        dialog.close();
      } else {
        dialog.showModal();
      }
    }
  });
}

/**
 * Accessible tabs with focusgroup="tablist nomemory", hidden="until-found",
 * beforematch sync, and keyboard ArrowLeft/ArrowRight fallback when focusgroup is absent.
 */
export function initTabs(
  container: HTMLElement,
  onSelect?: (tabId: string) => void
): { selectTab: (tabId: string, moveFocus?: boolean) => void } {
  const tablist = container.querySelector<HTMLElement>('[role="tablist"]');
  const tabs = Array.from(container.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
  const panels = Array.from(container.querySelectorAll<HTMLElement>('[role="tabpanel"]'));
  const supportsFocusGroup = Object.hasOwn(HTMLElement.prototype, 'focusGroup');

  // Under Chrome's native focusgroup="tablist nomemory", setting tabindex="-1" excludes
  // inactive tabs from native arrow-key navigation. Only apply roving tabindex when
  // native focusgroup is NOT supported.
  const syncTabIndex = (tab: HTMLButtonElement, active: boolean) => {
    if (supportsFocusGroup) {
      tab.removeAttribute('tabindex');
    } else {
      tab.tabIndex = active ? 0 : -1;
    }
  };

  for (const tab of tabs) {
    const active = tab.getAttribute('aria-selected') === 'true';
    tab.toggleAttribute('focusgroupstart', active);
    syncTabIndex(tab, active);
  }

  const selectTab = (tabId: string, moveFocus = false) => {
    const target = tabs.find((t) => t.id === tabId || t.dataset.tab === tabId) || tabs[0];
    if (!target) return;

    for (const tab of tabs) {
      const active = tab === target;
      tab.setAttribute('aria-selected', String(active));
      tab.toggleAttribute('focusgroupstart', active);
      syncTabIndex(tab, active);
    }

    for (const panel of panels) {
      const match = panel.getAttribute('aria-labelledby') === target.id;
      if (match) {
        panel.removeAttribute('hidden');
      } else {
        panel.setAttribute('hidden', 'until-found');
      }
    }

    if (moveFocus) {
      target.focus();
    }
    target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    onSelect?.(target.dataset.tab || target.id);
  };

  for (const tab of tabs) {
    tab.addEventListener('click', () => selectTab(tab.id, false));
  }

  // Fallback arrow navigation when native focusgroup is not available
  if (tablist && !supportsFocusGroup) {
    tablist.addEventListener('keydown', (event) => {
      const idx = tabs.indexOf(document.activeElement as HTMLButtonElement);
      if (idx === -1) return;
      if (event.key === 'ArrowRight') {
        event.preventDefault();
        selectTab(tabs[(idx + 1) % tabs.length].id, true);
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        selectTab(tabs[(idx - 1 + tabs.length) % tabs.length].id, true);
      } else if (event.key === 'Home') {
        event.preventDefault();
        selectTab(tabs[0].id, true);
      } else if (event.key === 'End') {
        event.preventDefault();
        selectTab(tabs[tabs.length - 1].id, true);
      }
    });
  }

  for (const panel of panels) {
    panel.addEventListener('beforematch', () => {
      const labelId = panel.getAttribute('aria-labelledby');
      if (labelId) selectTab(labelId, false);
    });
  }

  return { selectTab };
}

const esCollator = new Intl.Collator('es', { numeric: true, sensitivity: 'base' });

/**
 * Modern Web Guidance sortable table using invoker commands (`command="--sort"`)
 * with strict feature-detected fallback so Chrome 135+ never double-sorts.
 * Reorders existing <tr> DOM nodes via moveBefore() / appendChild().
 */
export function bindSortableTable(
  table: HTMLTableElement,
  statusEl: HTMLElement | null,
  customSortHandler?: (columnKey: string, direction: 'ascending' | 'descending', th: HTMLTableCellElement) => void
): void {
  const sortBy = (button: HTMLButtonElement) => {
    const th = button.closest('th') as HTMLTableCellElement | null;
    const theadRow = table.tHead?.rows[0];
    const tbody = table.tBodies[0];
    if (!th || !theadRow || !tbody) return;

    const current = th.getAttribute('aria-sort');
    const direction: 'ascending' | 'descending' = current === 'ascending' ? 'descending' : 'ascending';

    for (const cell of Array.from(theadRow.cells)) {
      cell.removeAttribute('aria-sort');
    }
    th.setAttribute('aria-sort', direction);

    const colKey = th.dataset.key || '';
    if (customSortHandler) {
      customSortHandler(colKey, direction, th);
      if (statusEl) {
        const dirEs = direction === 'ascending' ? 'ascendente' : 'descendente';
        statusEl.textContent = `Tabla ordenada por ${button.textContent?.trim() || ''}, orden ${dirEs}.`;
      }
      return;
    }

    const colIndex = th.cellIndex;
    const colType = th.dataset.type || 'text';
    const factor = direction === 'ascending' ? 1 : -1;

    const rowsWithKeys = Array.from(tbody.rows).map((row) => {
      const cell = row.cells[colIndex];
      const raw = cell?.dataset.value ?? cell?.textContent?.trim() ?? '';
      return {
        row,
        val: colType === 'number' ? Number(raw) : raw,
      };
    });

    rowsWithKeys.sort((a, b) => {
      if (colType === 'number') {
        const na = Number.isFinite(a.val as number) ? (a.val as number) : -Infinity;
        const nb = Number.isFinite(b.val as number) ? (b.val as number) : -Infinity;
        return factor * (na - nb);
      }
      return factor * esCollator.compare(String(a.val), String(b.val));
    });

    const moveRow = (row: HTMLTableRowElement) => {
      const parent = tbody as HTMLTableSectionElement & {
        moveBefore?: (node: Node, child: Node | null) => void;
      };
      if (typeof parent.moveBefore === 'function') {
        parent.moveBefore(row, null);
      } else {
        tbody.appendChild(row);
      }
    };

    for (const item of rowsWithKeys) {
      moveRow(item.row);
    }

    if (statusEl) {
      const dirEs = direction === 'ascending' ? 'ascendente' : 'descendente';
      statusEl.textContent = `Ordenado por ${button.textContent?.trim() || ''}, ${dirEs}, ${rowsWithKeys.length} filas.`;
    }
  };

  table.addEventListener('command', (event: Event) => {
    const cmdEvent = event as Event & { command?: string; source?: Element | null };
    if (cmdEvent.command === '--sort' && cmdEvent.source instanceof HTMLButtonElement) {
      sortBy(cmdEvent.source);
    }
  });

  // MANDATORY guard: only bind click listener when invoker commands are NOT natively supported
  if (!('commandForElement' in HTMLButtonElement.prototype)) {
    table.tHead?.querySelectorAll<HTMLButtonElement>('button[command="--sort"]').forEach((button) => {
      button.addEventListener('click', () => sortBy(button));
    });
  }
}

export function initShell(): void {
  initResponsiveNavbar();
  initSearchDialog();
}
