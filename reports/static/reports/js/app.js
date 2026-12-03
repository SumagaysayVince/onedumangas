// One Dumangas shared browser behavior.
// Keep this file small and sectioned: maps, charts, image previews, and theme.

(function () {
  'use strict';

  const DUMANGAS_CENTER = [10.8215809, 122.712398];
  const THEME_KEY = 'oneDumangasTheme';
  const SAFE_MAP_MAX_ZOOM = 16;
  const TILE_URL =
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';
  const TILE_ATTRIBUTION =
    'Tiles &copy; Esri &mdash; Source: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom, MapmyIndia, OpenStreetMap contributors, and the GIS User Community';

  let submitMap = null;
  let submitMarker = null;
  const localizedText = JSON.parse(byId('ui-text')?.textContent || '{}') || {};

  function uiText(key, fallback) {
    return localizedText[key] || fallback;
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function escapeHtml(value) {
    const div = document.createElement('div');
    div.textContent = value == null ? '' : String(value);
    return div.innerHTML;
  }

  function cssVar(name, fallback) {
    const value = getComputedStyle(document.documentElement)
      .getPropertyValue(name)
      .trim();
    return value || fallback;
  }

  function isFiniteCoordinate(lat, lng) {
    return Number.isFinite(Number(lat)) && Number.isFinite(Number(lng));
  }

  function isNullIslandCoordinate(lat, lng) {
    return Math.abs(Number(lat)) < 0.000001 && Math.abs(Number(lng)) < 0.000001;
  }

  function isUsableCoordinate(lat, lng) {
    return isFiniteCoordinate(lat, lng) && !isNullIslandCoordinate(lat, lng);
  }

  function isLeafletReady() {
    return typeof window.L !== 'undefined';
  }

  function isLeafletMapInitialized(el) {
    return Boolean(el && el._leaflet_id);
  }

  function safeMapZoom(zoom) {
    const value = Number(zoom);
    return Math.min(Number.isFinite(value) ? value : SAFE_MAP_MAX_ZOOM, SAFE_MAP_MAX_ZOOM);
  }

  function createBaseTileLayer() {
    return L.tileLayer(TILE_URL, {
      maxZoom: SAFE_MAP_MAX_ZOOM,
      maxNativeZoom: SAFE_MAP_MAX_ZOOM,
      attribution: TILE_ATTRIBUTION
    });
  }

  function setLoading(button, html) {
    if (!button) {
      return function () {};
    }

    const originalHtml = button.innerHTML;
    button.disabled = true;
    button.innerHTML = html;

    return function resetButton() {
      button.disabled = false;
      button.innerHTML = originalHtml;
    };
  }

  function confirmDelete(formId, message) {
    const form = byId(formId);
    if (form && window.confirm(message || uiText('deleteItem', 'Delete this item?'))) {
      form.submit();
    }
  }

  function ensureSubmitMapControls(mapEl) {
    if (byId('map-control-wrapper')) {
      return;
    }

    const wrapper = document.createElement('div');
    wrapper.id = 'map-control-wrapper';
    wrapper.style.marginBottom = '12px';
    wrapper.innerHTML = `
      <div class="map-control-bar">
        <input
          type="text"
          id="map-search-input"
          class="map-search-input"
        >
        <button type="button" id="map-search-btn" class="map-search-btn">
          <i class="ti ti-search"></i>
          ${escapeHtml(uiText('search', 'Search'))}
        </button>
        <button type="button" id="map-current-location-btn" class="map-location-btn">
          <i class="ti ti-current-location"></i>
          ${escapeHtml(uiText('useLocation', 'Use my location'))}
        </button>
      </div>
    `;

    wrapper.querySelector('input').placeholder = uiText('searchLocation', 'Search location...');
    mapEl.parentNode.insertBefore(wrapper, mapEl);
  }

  function initSubmitMap() {
    const mapEl = byId('submit-map');
    const latInput = byId('id_latitude');
    const lngInput = byId('id_longitude');

    if (
      submitMap ||
      !mapEl ||
      !latInput ||
      !lngInput ||
      mapEl.dataset.customMap === 'true' ||
      mapEl.dataset.readonlyMap === 'true' ||
      isLeafletMapInitialized(mapEl)
    ) {
      return;
    }

    const clearButton = byId('clear-location');
    const pinCenterButton = byId('pin-map-center');
    if (!isLeafletReady()) {
      console.error('Leaflet is not loaded.');
      if (clearButton) {
        mapEl.textContent = uiText('mapUnavailable', 'The map could not be loaded. You can still describe the location above.');
        mapEl.classList.add('guest-map-unavailable');
      }
      return;
    }

    ensureSubmitMapControls(mapEl);

    submitMap = L.map('submit-map', {
      center: DUMANGAS_CENTER,
      zoom: 13,
      maxZoom: SAFE_MAP_MAX_ZOOM,
      zoomControl: true,
      scrollWheelZoom: !pinCenterButton
    });

    mapEl.dataset.leafletInitialized = 'true';
    createBaseTileLayer().addTo(submitMap);

    function updateCoordinateLabel(latText, lngText) {
      const label = byId('coord-label');
      if (!label) {
        return;
      }

      label.innerHTML = `
        <i class="ti ti-map-pin" aria-hidden="true"></i>
        ${escapeHtml(uiText('locationPinned', 'Location pinned:'))}
        <strong>${latText}, ${lngText}</strong>
      `;
      label.style.color = 'var(--green)';
    }

    function placeMarker(lat, lng) {
      if (!isUsableCoordinate(lat, lng)) {
        console.error('Invalid map coordinates:', lat, lng);
        return;
      }

      const latitude = Number(lat);
      const longitude = Number(lng);
      const latText = latitude.toFixed(6);
      const lngText = longitude.toFixed(6);

      latInput.value = latText;
      lngInput.value = lngText;

      if (!submitMarker) {
        submitMarker = L.marker([latitude, longitude], {
          draggable: true
        }).addTo(submitMap);

        submitMarker.on('dragend', function () {
          const position = submitMarker.getLatLng();
          placeMarker(position.lat, position.lng);
        });
      } else {
        submitMarker.setLatLng([latitude, longitude]);
      }

      updateCoordinateLabel(latText, lngText);
      if (clearButton) {
        clearButton.disabled = false;
      }
      submitMap.setView([latitude, longitude], safeMapZoom(Math.max(submitMap.getZoom(), 15)));
      submitMarker
        .bindPopup(`
          <strong>${escapeHtml(uiText('reportLocation', 'Report location'))}</strong><br>
          <span style="font-size:11px">${latText}, ${lngText}</span>
        `)
        .openPopup();
    }

    async function searchLocation() {
      const input = byId('map-search-input');
      const query = input ? input.value.trim() : '';

      if (!query) {
        return;
      }

      const resetButton = setLoading(
        byId('map-search-btn'),
        `<i class="ti ti-loader-2"></i> ${escapeHtml(uiText('searching', 'Searching...'))}`
      );

      try {
        const params = new URLSearchParams({
          format: 'json',
          q: query,
          limit: '1'
        });
        const response = await fetch(
          `https://nominatim.openstreetmap.org/search?${params.toString()}`
        );

        if (!response.ok) {
          throw new Error(`Search request failed: ${response.status}`);
        }

        const data = await response.json();
        if (!data.length) {
          alert(uiText('locationNotFound', 'Location not found. Try a more specific address or landmark.'));
          return;
        }

        submitMap.setView([Number(data[0].lat), Number(data[0].lon)], safeMapZoom(16));
        placeMarker(data[0].lat, data[0].lon);
      } catch (error) {
        console.error('Location search failed:', error);
        alert(uiText('locationSearchFailed', 'Location search failed. Please try again.'));
      } finally {
        resetButton();
      }
    }

    function useCurrentLocation() {
      if (!navigator.geolocation) {
        alert(uiText('locationUnsupported', 'Your browser does not support location services.'));
        return;
      }

      const resetButton = setLoading(
        byId('map-current-location-btn'),
        `<i class="ti ti-loader-2"></i> ${escapeHtml(uiText('locating', 'Locating...'))}`
      );

      navigator.geolocation.getCurrentPosition(
        function (position) {
          const lat = position.coords.latitude;
          const lng = position.coords.longitude;
          submitMap.setView([lat, lng], safeMapZoom(17));
          placeMarker(lat, lng);
          resetButton();
        },
        function (error) {
          const messages = {
            1: uiText('locationDenied', 'Location permission was denied. Please allow location access in your browser.'),
            2: uiText('locationUndetermined', 'Your location could not be determined.'),
            3: uiText('locationTimedOut', 'Location request timed out. Please try again.')
          };

          console.error('Geolocation error:', error);
          alert(messages[error.code] || uiText('locationFailed', 'Could not get your current location.'));
          resetButton();
        },
        {
          enableHighAccuracy: true,
          timeout: 10000,
          maximumAge: 0
        }
      );
    }

    submitMap.on('click', function (event) {
      placeMarker(event.latlng.lat, event.latlng.lng);
    });

    const searchButton = byId('map-search-btn');
    const locationButton = byId('map-current-location-btn');
    const searchInput = byId('map-search-input');

    if (searchButton) {
      searchButton.addEventListener('click', searchLocation);
    }

    if (locationButton) {
      locationButton.disabled = false;
      locationButton.addEventListener('click', useCurrentLocation);
    }
    if (pinCenterButton) {
      pinCenterButton.disabled = false;
      pinCenterButton.closest('.guest-map-controls').hidden = false;
      pinCenterButton.addEventListener('click', function () {
        const center = submitMap.getCenter();
        placeMarker(center.lat, center.lng);
      });
    }

    if (clearButton) {
      const label = byId('coord-label');
      const unpinnedLabel = label.innerHTML;
      clearButton.addEventListener('click', function () {
        submitMarker.remove();
        submitMarker = null;
        latInput.value = '';
        lngInput.value = '';
        label.innerHTML = unpinnedLabel;
        label.style.removeProperty('color');
        clearButton.disabled = true;
      });
    }

    if (searchInput) {
      searchInput.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') {
          event.preventDefault();
          searchLocation();
        }
      });
    }

    if (latInput.value.trim() && lngInput.value.trim() && isUsableCoordinate(latInput.value, lngInput.value)) {
      submitMap.setView([Number(latInput.value), Number(lngInput.value)], safeMapZoom(16));
      placeMarker(latInput.value, lngInput.value);
    } else if (isNullIslandCoordinate(latInput.value, lngInput.value)) {
      latInput.value = '';
      lngInput.value = '';
    }

    setTimeout(function () {
      submitMap.invalidateSize();
    }, 200);
  }

  function initAdminMap(pins) {
    const mapEl = byId('admin-map');

    if (!mapEl || !isLeafletReady() || isLeafletMapInitialized(mapEl)) {
      return;
    }

    const map = L.map('admin-map', {
      maxZoom: SAFE_MAP_MAX_ZOOM
    }).setView(DUMANGAS_CENTER, 13);
    mapEl.dataset.leafletInitialized = 'true';
    createBaseTileLayer().addTo(map);

    const markers = (Array.isArray(pins) ? pins : []).map(function (pin) {
      const marker = L.circleMarker([pin.lat, pin.lng], {
        radius: pin.priority === 'critical' ? 12 : 9,
        fillColor: pin.color,
        color: '#fff',
        weight: 2,
        fillOpacity: 0.9
      });

      marker.bindPopup(`
        <strong style="font-size:13px">${escapeHtml(pin.title)}</strong><br>
        <span style="font-size:11px;color:var(--gray-600)">${escapeHtml(pin.category)}</span><br>
        <span style="
          font-size:11px;
          background:${pin.color}22;
          color:${pin.color};
          padding:1px 6px;
          border-radius:4px;
          font-weight:600
        ">
          ${escapeHtml(pin.priority_label || pin.priority).toUpperCase()}
        </span>
      `);
      return { marker, priority: pin.priority };
    });

    const priorityFilter = byId('admin-map-priority');
    const filterStatus = byId('admin-map-filter-status');

    function applyPriorityFilter() {
      const selectedPriority = priorityFilter?.value;
      let hasVisiblePins = false;

      markers.forEach(function ({ marker, priority }) {
        if (!selectedPriority || priority === selectedPriority) {
          marker.addTo(map);
          hasVisiblePins = true;
        } else {
          marker.remove();
        }
      });

      if (filterStatus) {
        filterStatus.textContent = hasVisiblePins ? '' : filterStatus.dataset.emptyMessage;
      }
    }

    applyPriorityFilter();
    if (priorityFilter) {
      priorityFilter.addEventListener('change', applyPriorityFilter);
      priorityFilter.disabled = false;
    }

    setTimeout(function () {
      map.invalidateSize();
    }, 150);
  }

  function applyAdminChartTheme(chart) {
    const textColor = cssVar('--gray-600', '#4c5c70');
    const mutedColor = cssVar('--gray-400', '#748397');
    const gridColor = cssVar('--gray-200', '#d9e2ec');
    const barColor = cssVar('--blue', '#1f5f99');

    chart.data.datasets.forEach(function (dataset) {
      dataset.backgroundColor = barColor;
      dataset.borderColor = barColor;
    });

    chart.options.scales.x.ticks.color = textColor;
    chart.options.scales.y.ticks.color = mutedColor;
    chart.options.scales.y.grid.color = gridColor;
    chart.update('none');
  }

  function chartReportCount(count) {
    const unit = count === 1 ? uiText('reportCountOne', 'report') : uiText('reportCountMany', 'reports');
    return `${count} ${unit}`;
  }

  function initAdminCharts(categoryData) {
    const canvas = byId('bar-chart');
    const rows = Array.isArray(categoryData) ? categoryData : [];

    if (typeof Chart === 'undefined' || !canvas || !rows.length) {
      return;
    }

    const chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: rows.map(function (item) {
          return item.label;
        }),
        datasets: [
          {
            label: uiText('reports', 'Reports'),
            data: rows.map(function (item) {
              return item.count;
            }),
            backgroundColor: cssVar('--blue', '#1f5f99'),
            borderColor: cssVar('--blue', '#1f5f99'),
            borderWidth: 1,
            borderRadius: 4,
            maxBarThickness: 34
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (ctx) {
                return chartReportCount(ctx.parsed.y);
              }
            }
          }
        },
        scales: {
          x: {
            ticks: { color: cssVar('--gray-600', '#4c5c70'), font: { size: 10 } },
            grid: { display: false }
          },
          y: {
            beginAtZero: true,
            ticks: { precision: 0, color: cssVar('--gray-400', '#748397'), font: { size: 10 } },
            grid: { color: cssVar('--gray-200', '#d9e2ec') }
          }
        }
      }
    });

    window.addEventListener('oneDumangasThemeChange', function () {
      applyAdminChartTheme(chart);
    });
  }

  function applyDashboardChartTheme(chart) {
    const textColor = cssVar('--brand-ink', '#294b63');
    const gridColor = cssVar('--gray-200', '#d9e2ec');
    const surfaceColor = cssVar('--surface', '#ffffff');

    if (chart.options.plugins && chart.options.plugins.legend) {
      chart.options.plugins.legend.labels.color = textColor;
    }

    if (chart.options.scales) {
      Object.keys(chart.options.scales).forEach(function (key) {
        const scale = chart.options.scales[key];
        if (scale.ticks) {
          scale.ticks.color = textColor;
        }
        if (scale.grid) {
          scale.grid.color = key === 'x' ? 'transparent' : gridColor;
        }
      });
    }

    if (chart.config.type === 'doughnut') {
      chart.data.datasets.forEach(function (dataset) {
        dataset.borderColor = surfaceColor;
      });
    }

    chart.update('none');
  }

  function initAdminDashboardCharts(chartData) {
    const payload = chartData || {};
    const trendCanvas = byId('trend-chart');
    const priorityCanvas = byId('priority-chart');
    const charts = [];

    if (typeof Chart === 'undefined') {
      return;
    }

    if (trendCanvas && !trendCanvas.dataset.chartInitialized) {
      const trendRows = Array.isArray(payload.trend) ? payload.trend : [];
      if (trendRows.length) {
        trendCanvas.dataset.chartInitialized = 'true';
        charts.push(new Chart(trendCanvas, {
          type: 'line',
          data: {
            labels: trendRows.map(function (item) {
              return item.label;
            }),
            datasets: [
              {
                label: uiText('submitted', 'Submitted'),
                data: trendRows.map(function (item) {
                  return item.submitted;
                }),
                borderColor: cssVar('--blue', '#2463a8'),
                backgroundColor: 'rgba(36, 99, 168, 0.12)',
                tension: 0.35,
                fill: true,
                pointRadius: 4,
                pointHoverRadius: 6
              },
              {
                label: uiText('resolved', 'Resolved'),
                data: trendRows.map(function (item) {
                  return item.resolved;
                }),
                borderColor: cssVar('--green', '#247a53'),
                borderDash: [6, 4],
                backgroundColor: 'rgba(36, 122, 83, 0.10)',
                tension: 0.35,
                fill: true,
                pointStyle: 'rectRot',
                pointRadius: 4,
                pointHoverRadius: 6
              }
            ]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
              legend: {
                position: 'bottom',
                labels: {
                  usePointStyle: true,
                  font: { size: 13, weight: '600' }
                }
              },
              tooltip: {
                callbacks: {
                  label: function (ctx) {
                    return `${ctx.dataset.label}: ${chartReportCount(ctx.parsed.y)}`;
                  }
                }
              }
            },
            scales: {
              x: {
                ticks: { font: { size: 12 } },
                grid: { display: false }
              },
              y: {
                beginAtZero: true,
                ticks: { precision: 0, font: { size: 12 } },
                grid: { color: cssVar('--gray-200', '#d9e2ec') }
              }
            }
          }
        }));
      }
    }

    if (priorityCanvas && !priorityCanvas.dataset.chartInitialized) {
      const priorityRows = Array.isArray(payload.priority) ? payload.priority : [];
      if (priorityRows.length) {
        priorityCanvas.dataset.chartInitialized = 'true';
        charts.push(new Chart(priorityCanvas, {
          type: 'doughnut',
          data: {
            labels: priorityRows.map(function (item) {
              return item.label;
            }),
            datasets: [
              {
                data: priorityRows.map(function (item) {
                  return item.count;
                }),
                backgroundColor: priorityRows.map(function (item) {
                  return item.color;
                }),
                borderColor: cssVar('--surface', '#ffffff'),
                borderWidth: 2
              }
            ]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '62%',
            plugins: {
              legend: {
                position: 'bottom',
                labels: {
                  boxWidth: 12,
                  font: { size: 13, weight: '600' }
                }
              },
              tooltip: {
                callbacks: {
                  label: function (ctx) {
                    return `${ctx.label}: ${chartReportCount(ctx.parsed)}`;
                  }
                }
              }
            }
          }
        }));
      }
    }

    charts.forEach(applyDashboardChartTheme);
    window.addEventListener('oneDumangasThemeChange', function () {
      charts.forEach(applyDashboardChartTheme);
    });
  }

  function initImagePreview(inputId, previewId) {
    const input = byId(inputId);
    const preview = byId(previewId);

    if (!input || !preview) {
      return;
    }

    input.addEventListener('change', function () {
      const file = input.files && input.files[0];

      if (!file || !file.type.startsWith('image/')) {
        preview.removeAttribute('src');
        preview.style.display = 'none';
        return;
      }

      const url = URL.createObjectURL(file);
      preview.src = url;
      preview.style.display = 'block';
      preview.onload = function () {
        URL.revokeObjectURL(url);
      };
    });
  }

  function readStoredTheme() {
    try {
      return window.localStorage.getItem(THEME_KEY);
    } catch (error) {
      return null;
    }
  }

  function saveTheme(theme) {
    try {
      window.localStorage.setItem(THEME_KEY, theme);
    } catch (error) {
      // Some browsers block localStorage in private browsing.
    }
  }

  function preferredTheme() {
    const storedTheme = readStoredTheme();
    if (storedTheme === 'dark' || storedTheme === 'light') {
      return storedTheme;
    }

    return window.matchMedia &&
      window.matchMedia('(prefers-color-scheme: dark)').matches
      ? 'dark'
      : 'light';
  }

  function applyTheme(theme) {
    const nextTheme = theme === 'dark' ? 'dark' : 'light';
    const isDark = nextTheme === 'dark';
    const toggle = byId('theme-toggle');

    document.documentElement.dataset.theme = nextTheme;

    if (!toggle) {
      return;
    }

    const label = isDark
      ? uiText('switchToLight', 'Switch to light mode')
      : uiText('switchToDark', 'Switch to dark mode');
    toggle.setAttribute('aria-pressed', isDark ? 'true' : 'false');
    toggle.setAttribute('title', label);
    toggle.setAttribute('aria-label', label);
    toggle.innerHTML = `
      <i class="ti ti-${isDark ? 'sun' : 'moon'}"></i>
      <span>${escapeHtml(isDark ? uiText('light', 'Light') : uiText('dark', 'Dark'))}</span>
    `;

    window.dispatchEvent(new CustomEvent('oneDumangasThemeChange', {
      detail: { theme: nextTheme }
    }));
  }

  function initThemeToggle() {
    let toggle = byId('theme-toggle');

    if (!toggle) {
      toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.id = 'theme-toggle';
      toggle.className = 'theme-toggle';

      const topbarRight = document.querySelector('.topbar .topbar-right');
      const dashboardSidebar = document.querySelector('.dashboard-app .sidebar');
      if (topbarRight) {
        topbarRight.insertBefore(toggle, topbarRight.firstChild);
      } else if (dashboardSidebar) {
        const logoutLink = dashboardSidebar.querySelector('.nav-link-danger');
        toggle.classList.add('dashboard-theme-toggle');
        if (logoutLink) {
          dashboardSidebar.insertBefore(toggle, logoutLink);
        } else {
          dashboardSidebar.appendChild(toggle);
        }
      } else {
        toggle.classList.add('theme-toggle-floating');
        document.body.appendChild(toggle);
      }
    }

    toggle.addEventListener('click', function () {
      const nextTheme =
        document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      saveTheme(nextTheme);
      applyTheme(nextTheme);
    });

    applyTheme(preferredTheme());
  }

  function initMobileNavigation() {
    const sidebar = document.querySelector('.app-wrap > .sidebar');
    if (!sidebar) {
      return;
    }
    const layout = sidebar.parentElement;
    const mobile = window.matchMedia('(max-width:900px)');
    const toggle = document.createElement('button');
    const menuLabel = document.createElement('span');
    sidebar.id = sidebar.id || 'account-navigation';
    layout.classList.add('has-mobile-navigation');
    toggle.type = 'button';
    toggle.className = 'mobile-nav-toggle';
    toggle.setAttribute('aria-controls', sidebar.id);
    const title = document.createElement('span');
    title.textContent = uiText('navigation', 'Navigation');
    toggle.append(title, menuLabel);
    layout.insertBefore(toggle, sidebar);

    function setOpen(open) {
      sidebar.classList.toggle('is-mobile-open', open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open
        ? uiText('closeNavigation', 'Close navigation menu')
        : uiText('openNavigation', 'Open navigation menu'));
      const label = open ? uiText('closeMenu', 'Close menu') : uiText('menu', 'Menu');
      menuLabel.innerHTML = `<i class="ti ti-${open ? 'x' : 'menu-2'}"></i>${escapeHtml(label)}`;
    }
    toggle.addEventListener('click', function () {
      setOpen(toggle.getAttribute('aria-expanded') !== 'true');
    });
    sidebar.addEventListener('click', function (event) {
      if (mobile.matches && event.target.closest('a[href]')) {
        setOpen(false);
      }
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && mobile.matches && toggle.getAttribute('aria-expanded') === 'true') {
        setOpen(false);
        toggle.focus();
      }
    });
    mobile.addEventListener('change', function () { setOpen(false); });
    setOpen(false);
  }

  function initLanguageMenu() {
    const menu = document.querySelector('.language-menu');
    if (!menu) return;

    document.addEventListener('click', function (event) {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
    menu.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && menu.open) {
        menu.open = false;
        menu.querySelector('summary').focus();
      }
    });
  }

  function initSharedPageBehavior() {
    initSubmitMap();
    initThemeToggle();
    initMobileNavigation();
    initLanguageMenu();
    initImagePreview('id_photo', 'photo-preview');
    initImagePreview('id_brgy_validation_photo', 'brgy-validation-photo-preview');
    initImagePreview('id_image', 'announcement-image-preview');
  }

  window.confirmDelete = confirmDelete;
  window.createBaseTileLayer = createBaseTileLayer;
  window.ONE_DUMANGAS_MAP_MAX_ZOOM = SAFE_MAP_MAX_ZOOM;
  window.initSubmitMap = initSubmitMap;
  window.initAdminMap = initAdminMap;
  window.initAdminCharts = initAdminCharts;
  window.initAdminDashboardCharts = initAdminDashboardCharts;

  document.addEventListener('DOMContentLoaded', initSharedPageBehavior);
}());
