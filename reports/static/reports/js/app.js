// One Dumangas shared browser behavior.
// Keep this file small and sectioned: maps, charts, image previews, and theme.

(function () {
  'use strict';

  const DUMANGAS_CENTER = [10.8215809, 122.712398];
  const THEME_KEY = 'oneDumangasTheme';
  const SATELLITE_TILE_URL =
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
  const SATELLITE_ATTRIBUTION =
    'Source: <a href="https://goto.arcgisonline.com/maps/World_Imagery">Esri</a>, Vantor, Earthstar Geographics, and the GIS User Community';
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

  function isNullIslandCoordinate(lat, lng) {
    return Math.abs(Number(lat)) < 0.000001 && Math.abs(Number(lng)) < 0.000001;
  }

  function isUsableCoordinate(lat, lng) {
    return Math.abs(Number(lat)) <= 90 && Math.abs(Number(lng)) <= 180 && !isNullIslandCoordinate(lat, lng);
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

  function createBaseTileLayer(url = TILE_URL, attribution = TILE_ATTRIBUTION) {
    return L.tileLayer(url, {
      maxZoom: SAFE_MAP_MAX_ZOOM,
      maxNativeZoom: SAFE_MAP_MAX_ZOOM,
      attribution
    });
  }

  function createSatellitePlaceLabels(map, loadLocations) {
    const labels = L.layerGroup();
    let places = [];

    function render() {
      labels.clearLayers();
      const zoom = map.getZoom();
      const bounds = map.getBounds();
      const tooltips = [];

      for (const place of places) {
        const coordinates = [place.latitude, place.longitude];
        if (zoom < place.labelZoom || !bounds.contains(coordinates)) continue;

        const text = document.createElement('span');
        text.textContent = place.mapLabel || place.name;
        const tooltip = L.tooltip({
          pane: 'overlayPane',
          direction: 'center',
          className: 'satellite-place-label',
          opacity: 1
        }).setLatLng(coordinates).setContent(text);
        labels.addLayer(tooltip);
        tooltips.push(tooltip);
      }

      const container = map.getContainer();
      const mapBox = container.getBoundingClientRect();
      const occupied = Array.from(container.querySelectorAll('.leaflet-control'), control => control.getBoundingClientRect());
      const positioned = tooltips.map(tooltip => ({ tooltip, box: tooltip.getElement().getBoundingClientRect() }));
      const gap = 4;

      for (const { tooltip, box } of positioned) {
        const clipped = box.left < mapBox.left || box.top < mapBox.top || box.right > mapBox.right || box.bottom > mapBox.bottom;
        const overlaps = occupied.some(other => box.left < other.right + gap && box.right > other.left - gap
          && box.top < other.bottom + gap && box.bottom > other.top - gap);
        if (clipped || overlaps) {
          labels.removeLayer(tooltip);
        } else {
          occupied.push(box);
        }
      }
    }

    labels.on('add', function () {
      map.on('moveend', render);
      loadLocations().then(function (locations) {
        places = locations.filter(place => place.labelZoom).sort((a, b) => a.labelZoom - b.labelZoom);
        if (map.hasLayer(labels)) render();
      }).catch(function (error) {
        console.warn('Could not load satellite place labels.', error);
      });
    });
    labels.on('remove', function () {
      map.off('moveend', render);
      labels.clearLayers();
    });
    return labels;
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

  function normalizeLocationName(name) {
    return name.normalize('NFKD').toLowerCase()
      .replace(/\p{Mark}/gu, '')
      .replace(/[^\p{Letter}\p{Number}]+/gu, ' ')
      .trim()
      .replace(/\bbrgy\b/g, 'barangay')
      .replace(/\brd$/g, 'road')
      .replace(/\bst$/g, 'street');
  }

  function findReportLocations(locations, query) {
    const name = normalizeLocationName(query);
    if (!name) return [];

    const words = name.split(' ');
    const localWords = words.filter(word => word !== 'dumangas' && word !== 'iloilo');
    const terms = localWords.length ? localWords : words;
    const matches = [];

    for (const location of locations) {
      const names = [location.name, ...(location.aliases || [])].map(normalizeLocationName);
      const nameWords = names.join(' ').split(' ');
      if (names.includes(name)) {
        matches.push({ location, rank: 0 });
      } else if (terms.every(term => nameWords.includes(term))) {
        matches.push({ location, rank: 1 });
      } else if (terms.every(term => nameWords.includes(term) || (
        /^\p{Letter}{2,}$/u.test(term) && nameWords.some(word => word.startsWith(term))
      ))) {
        matches.push({ location, rank: 2 });
      }
    }

    const exact = matches.filter(match => match.rank === 0);
    return (exact.length ? exact : matches.sort((a, b) => a.rank - b.rank))
      .slice(0, 5).map(match => match.location);
  }

  function initBarangayDetection(map, latInput, lngInput, accuracyInput) {
    const barangay = byId('id_barangay');
    const detected = byId('id_barangay_detected');
    const status = byId('barangay-detection-status');
    const action = byId('barangay-detection-action');
    const button = byId('use-detected-barangay');
    const csrf = latInput.form?.querySelector('input[name="csrfmiddlewaretoken"]');
    if (!barangay || !detected || !status || !action || !button || !csrf) return;

    let request;
    let result;
    let outline;

    function setBarangay(name, automatic = false) {
      barangay.value = name;
      barangay.dispatchEvent(new Event('change', { bubbles: true }));
      detected.value = String(automatic);
    }

    function renderResult() {
      if (!result) return;

      if (result.status === 'matched') {
        const differentSelection = Boolean(barangay.value && barangay.value !== result.barangay);
        const message = differentSelection
          ? uiText('barangayMismatch', 'The pin is in {barangay}. Check the pin or update your barangay choice.')
          : uiText('barangayDetected', 'The pin is in {barangay}. Check the location before submitting.');
        status.textContent = message.replace('{barangay}', () => result.barangay);
        action.hidden = barangay.value === result.barangay;
      } else if (result.status === 'ambiguous') {
        const names = result.boundaries.features.map(feature => feature.properties.barangay);
        const message = uiText('barangayNearBoundary', 'Check the boundaries around this pin, then choose a barangay.');
        status.textContent = names.length <= 3 ? `${message} (${names.join(', ')})` : message;
      } else {
        status.textContent = uiText('barangayOutside', 'The pin is outside the mapped barangays. Check the pin or choose a barangay manually.');
      }
    }

    barangay.addEventListener('change', function () {
      detected.value = 'false';
      renderResult();
    });
    button.addEventListener('click', function () {
      if (result?.barangay) setBarangay(result.barangay);
    });

    return async function updateBarangay() {
      request?.abort();
      request = null;
      result = null;
      outline?.remove();
      outline = null;
      action.hidden = true;
      status.textContent = '';
      if (['true', '1'].includes(detected.value.toLowerCase())) {
        setBarangay('');
      }
      if (!latInput.value || !lngInput.value) return;

      const lookup = new AbortController();
      request = lookup;
      status.textContent = uiText('checkingBarangay', 'Checking the barangay boundary…');
      const body = new URLSearchParams({
        csrfmiddlewaretoken: csrf.value,
        latitude: latInput.value,
        longitude: lngInput.value,
        location_accuracy: accuracyInput?.value || ''
      });
      const timeout = setTimeout(() => lookup.abort(), 10000);
      try {
        const response = await fetch(status.dataset.url, { method: 'POST', body, signal: lookup.signal });
        if (!response.ok) throw new Error('The barangay lookup failed.');
        const match = await response.json();
        if (request !== lookup) return;

        result = match;
        if (result.barangay && !barangay.value) setBarangay(result.barangay, true);
        renderResult();
        if (result.boundaries.features.length) {
          outline = L.geoJSON(result.boundaries, {
            interactive: false,
            style: {
              color: result.status === 'matched' ? '#166534' : '#a16207',
              weight: 2,
              fillOpacity: 0.08
            }
          }).addTo(map);
        }
      } catch {
        if (request === lookup) {
          status.textContent = uiText('barangayLookupFailed', 'The barangay check could not be completed. You can choose a barangay manually.');
        }
      } finally {
        clearTimeout(timeout);
      }
    };
  }

  function initSubmitMap() {
    const mapEl = byId('submit-map');
    const latInput = byId('id_latitude');
    const lngInput = byId('id_longitude');
    const accuracyInput = byId('id_location_accuracy');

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
    const searchControls = byId('map-search-controls');
    const latitude = latInput.value.trim();
    const longitude = lngInput.value.trim();
    const hasValidPin = latitude && longitude && isUsableCoordinate(latitude, longitude);
    const coordLabel = byId('coord-label');
    const unpinnedLabel = coordLabel?.innerHTML;
    let pinVersion = 0;
    let pinSuggestedByPhoto = false;
    let detectBarangay;

    function clearPin() {
      pinSuggestedByPhoto = false;
      submitMarker?.remove();
      submitMarker = null;
      latInput.value = '';
      lngInput.value = '';
      if (accuracyInput) accuracyInput.value = '';
      detectBarangay?.();
      if (coordLabel) {
        coordLabel.innerHTML = unpinnedLabel;
        coordLabel.style.removeProperty('color');
      }
      if (clearButton) clearButton.disabled = true;
    }

    if (latitude && longitude && isNullIslandCoordinate(latitude, longitude)) {
      latInput.value = '';
      lngInput.value = '';
    }
    if (clearButton) {
      clearButton.disabled = !(latInput.value.trim() || lngInput.value.trim());
      clearButton.addEventListener('click', function () {
        pinVersion += 1;
        clearPin();
      });
    }
    if (!hasValidPin && (latInput.value.trim() || lngInput.value.trim()) && coordLabel) {
      coordLabel.textContent = uiText('invalidMapPin', 'This pin is invalid. Choose a new location or clear the pin.');
    }

    if (!isLeafletReady()) {
      console.error('Leaflet is not loaded.');
      mapEl.textContent = uiText('mapUnavailable', 'The map could not be loaded. You can still describe the location above.');
      if (pinCenterButton) {
        mapEl.classList.add('guest-map-unavailable');
      }
      return;
    }

    submitMap = L.map('submit-map', {
      center: DUMANGAS_CENTER,
      zoom: 13,
      maxZoom: SAFE_MAP_MAX_ZOOM,
      zoomControl: true,
      scrollWheelZoom: !pinCenterButton
    });

    detectBarangay = initBarangayDetection(submitMap, latInput, lngInput, accuracyInput);
    mapEl.dataset.leafletInitialized = 'true';
    const streetLayer = createBaseTileLayer().addTo(submitMap);
    const satelliteTiles = createBaseTileLayer(SATELLITE_TILE_URL, SATELLITE_ATTRIBUTION);
    const satelliteLayer = searchControls ? L.layerGroup([
      satelliteTiles,
      createSatellitePlaceLabels(submitMap, loadLocations)
    ]) : satelliteTiles;
    const mapTypes = L.control.layers({
      [escapeHtml(uiText('streetMap', 'Street'))]: streetLayer,
      [escapeHtml(uiText('satelliteMap', 'Satellite'))]: satelliteLayer
    }, {}, { collapsed: false }).addTo(submitMap);
    const mapTypesControl = mapTypes.getContainer();
    mapTypesControl.setAttribute('role', 'group');
    mapTypesControl.setAttribute('aria-label', uiText('mapType', 'Map type'));
    let locationsRequest = null;

    function loadLocations() {
      if (!locationsRequest) {
        const request = new AbortController();
        const timeout = setTimeout(function () { request.abort(); }, 10000);
        locationsRequest = fetch(searchControls.dataset.locationsUrl, { signal: request.signal })
          .then(function (response) {
            if (!response.ok) throw new Error(`Could not load the location index: ${response.status}`);
            return response.json();
          })
          .then(data => data.locations)
          .catch(function (error) {
            locationsRequest = null;
            throw error;
          })
          .finally(() => clearTimeout(timeout));
      }
      return locationsRequest;
    }

    function updateCoordinateLabel(latText, lngText, name) {
      const label = byId('coord-label');
      if (!label) {
        return;
      }

      label.innerHTML = `
        <i class="ti ti-map-pin" aria-hidden="true"></i>
        ${escapeHtml(uiText('locationPinned', 'Location pinned:'))}
        <strong>${name ? `${escapeHtml(name)} · ` : ''}${latText}, ${lngText}</strong>
      `;
      label.style.color = 'var(--green)';
    }

    function placeMarker(lat, lng, name = '', { photoSuggestion = false, accuracy = '' } = {}) {
      if (!isUsableCoordinate(lat, lng)) {
        console.error('Invalid map coordinates:', lat, lng);
        return;
      }

      const latitude = Number(lat);
      const longitude = Number(lng);
      const latText = latitude.toFixed(6);
      const lngText = longitude.toFixed(6);
      if (!photoSuggestion) pinVersion += 1;
      pinSuggestedByPhoto = photoSuggestion;

      latInput.value = latText;
      lngInput.value = lngText;
      if (accuracyInput) accuracyInput.value = accuracy;

      if (!submitMarker) {
        submitMarker = L.marker([latitude, longitude], {
          draggable: true
        }).addTo(submitMap);

        submitMarker.on('dragend', function () {
          const position = submitMap.wrapLatLng(submitMarker.getLatLng());
          placeMarker(position.lat, position.lng);
        });
      } else {
        submitMarker.setLatLng([latitude, longitude]);
      }

      updateCoordinateLabel(latText, lngText, name);
      if (clearButton) {
        clearButton.disabled = false;
      }
      const zoom = name ? SAFE_MAP_MAX_ZOOM : Math.max(submitMap.getZoom(), 15);
      submitMap.setView([latitude, longitude], safeMapZoom(zoom));
      submitMarker
        .bindPopup(`
          <strong>${escapeHtml(name || uiText('reportLocation', 'Report location'))}</strong><br>
          <span style="font-size:11px">${latText}, ${lngText}</span>
        `)
        .openPopup();
      detectBarangay?.();
    }

    function initPhotoLocation() {
      const photo = byId('id_photo');
      const status = byId('photo-location-status');
      const action = byId('photo-location-action');
      const button = byId('use-photo-location');
      if (!photo || !status || !action || !button) return;

      let photoVersion = 0;
      let coordinates = null;
      const photoLocation = uiText('photoLocation', 'Photo location');

      button.addEventListener('click', function () {
        if (coordinates) placeMarker(...coordinates, photoLocation);
      });

      async function readPhoto() {
        const version = ++photoVersion;
        const file = photo.files[0];
        if (pinSuggestedByPhoto) clearPin();
        coordinates = null;
        action.hidden = true;
        status.textContent = '';
        if (!file) return;

        const currentPinVersion = pinVersion;
        status.textContent = uiText('readingPhotoLocation', 'Reading photo location…');

        let tags;
        try {
          tags = await window.ExifReader.load(file, {
            expanded: true,
            includeOffsets: true,
            length: 'auto',
            includeTags: { exif: true, gps: true }
          });
        } catch {
          if (version === photoVersion) {
            status.textContent = uiText('photoLocationUnreadable', 'Could not read the photo location. You can set the pin on the map.');
          }
          return;
        }
        if (version !== photoVersion) return;

        const { Latitude, Longitude } = tags.gps || {};
        const latitudeRef = tags.exif?.GPSLatitudeRef?.value?.[0];
        const longitudeRef = tags.exif?.GPSLongitudeRef?.value?.[0];
        if (!['N', 'S'].includes(latitudeRef) || !['E', 'W'].includes(longitudeRef)
          || !Number.isFinite(Latitude) || !Number.isFinite(Longitude) || !isUsableCoordinate(Latitude, Longitude)) {
          status.textContent = uiText('photoLocationMissing', 'No GPS coordinates found in this photo. You can set the pin on the map.');
          return;
        }

        coordinates = [Latitude, Longitude];
        status.textContent = uiText('photoLocationFound', 'Photo GPS found. Check that the map pin marks the issue location.');
        action.hidden = false;
        if (currentPinVersion === pinVersion && !latInput.value.trim() && !lngInput.value.trim()) {
          placeMarker(...coordinates, photoLocation, { photoSuggestion: true });
        }
      }

      photo.addEventListener('change', readPhoto);
      if (photo.files.length) readPhoto();
    }

    function initLocationSearch() {
      if (!searchControls) {
        return;
      }
      const input = byId('map-search-input');
      const button = byId('map-search-btn');
      const status = byId('map-search-status');
      const results = byId('map-search-results');
      let pendingSearch = null;

      function selectLocation(location) {
        status.textContent = '';
        placeMarker(location.latitude, location.longitude, location.name);
      }

      function displayResults(locations) {
        status.textContent = uiText('chooseMapLocation', 'Choose a result to pin it on the map.');
        locations.forEach(function (location) {
          const item = document.createElement('li');
          const result = document.createElement('button');
          result.className = 'btn map-search-result';
          result.type = 'button';
          result.textContent = location.name;
          result.addEventListener('click', function () { selectLocation(location); });
          item.append(result);
          results.append(item);
        });
      }

      async function searchLocation() {
        const query = input.value.trim();
        if (!query || pendingSearch) {
          return;
        }

        const request = Symbol();
        pendingSearch = request;
        const version = ++pinVersion;
        results.replaceChildren();
        status.textContent = uiText('searching', 'Searching...');

        try {
          const locationIndex = await loadLocations();
          if (pendingSearch !== request) {
            return;
          }

          const locations = findReportLocations(locationIndex, query);
          if (!locations.length) {
            status.textContent = uiText('locationNotFound', 'No mapped location found. Try a nearby landmark or place the pin on the map.');
          } else if (locations.length === 1 && version === pinVersion) {
            selectLocation(locations[0]);
          } else {
            displayResults(locations);
          }
        } catch {
          if (pendingSearch === request) {
            status.textContent = uiText('locationSearchFailed', 'Location search failed. Please try again.');
          }
        } finally {
          if (pendingSearch === request) {
            pendingSearch = null;
          }
        }
      }

      button.addEventListener('click', searchLocation);
      input.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' && !event.isComposing) {
          event.preventDefault();
          searchLocation();
        }
      });
      input.addEventListener('input', function () {
        pendingSearch = null;
        status.textContent = '';
        results.replaceChildren();
      });
      submitMap.attributionControl.addAttribution('<a href="https://www.openstreetmap.org/copyright">&copy; OpenStreetMap</a>');
      searchControls.hidden = false;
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

      const version = ++pinVersion;
      navigator.geolocation.getCurrentPosition(
        function (position) {
          if (version === pinVersion) {
            const { latitude, longitude, accuracy } = position.coords;
            submitMap.setView([latitude, longitude], safeMapZoom(17));
            placeMarker(latitude, longitude, '', { accuracy });
          }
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
      const position = submitMap.wrapLatLng(event.latlng);
      placeMarker(position.lat, position.lng);
    });

    const locationButton = byId('map-current-location-btn');
    initLocationSearch();

    if (locationButton) {
      locationButton.disabled = false;
      locationButton.addEventListener('click', useCurrentLocation);
    }
    if (pinCenterButton) {
      pinCenterButton.disabled = false;
      pinCenterButton.closest('.guest-map-controls').hidden = false;
      pinCenterButton.addEventListener('click', function () {
        const center = submitMap.wrapLatLng(submitMap.getCenter());
        placeMarker(center.lat, center.lng);
      });
    }

    if (hasValidPin) {
      submitMap.setView([Number(latitude), Number(longitude)], safeMapZoom(16));
      placeMarker(latitude, longitude, '', { accuracy: accuracyInput?.value });
    }

    initPhotoLocation();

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
        const logoutForm = dashboardSidebar.querySelector('.logout-form');
        toggle.classList.add('dashboard-theme-toggle');
        if (logoutForm) {
          dashboardSidebar.insertBefore(toggle, logoutForm);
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
