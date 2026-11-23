(function () {
  'use strict';

  document.querySelectorAll('[data-barangay-picker]').forEach(function (picker) {
    const native = picker.querySelector('[data-barangay-native]');
    const select = native.querySelector('select');
    const combobox = picker.querySelector('.barangay-combobox');
    const input = combobox.querySelector('[role="combobox"]');
    const toggle = combobox.querySelector('.barangay-toggle');
    const popup = combobox.querySelector('.barangay-popup');
    const list = combobox.querySelector('[role="listbox"]');
    const status = combobox.querySelector('[role="status"]');
    const choices = Array.from(select.options).filter(option => option.value || !select.required);
    let activeIndex = -1;

    function highlight(index) {
      list.children[activeIndex]?.setAttribute('aria-selected', 'false');
      activeIndex = index;
      const active = list.children[index];
      if (active) {
        active.setAttribute('aria-selected', 'true');
        input.setAttribute('aria-activedescendant', active.id);
        active.scrollIntoView({ block: 'nearest' });
      } else {
        input.removeAttribute('aria-activedescendant');
      }
    }

    function showOptions(searchText = '') {
      const query = searchText.trim().toLowerCase();
      const matches = choices.filter(option => !query || (option.value && option.text.toLowerCase().includes(query)));
      const items = matches.map(function (option, index) {
        const item = document.createElement('li');
        item.id = `${list.id}-${index}`;
        item.dataset.value = option.value;
        item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', 'false');
        item.textContent = option.value ? option.text : picker.dataset.none;
        return item;
      });

      list.replaceChildren(...items);
      list.scrollTop = 0;
      popup.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      toggle.setAttribute('aria-label', picker.dataset.hide);
      status.textContent = matches.length ? '' : picker.dataset.noMatches;

      const index = query && matches.length ? 0 : matches.findIndex(option => option.value === select.value);
      highlight(index);
    }

    function close() {
      popup.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
      toggle.setAttribute('aria-label', picker.dataset.show);
      const selected = select.selectedOptions[0];
      input.value = selected?.value ? selected.text : '';
    }

    function choose(option) {
      select.value = option.dataset.value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    }

    input.addEventListener('focus', () => input.select());
    input.addEventListener('click', function () {
      if (popup.hidden) {
        input.select();
        showOptions();
      }
    });
    input.addEventListener('input', () => showOptions(input.value));
    input.addEventListener('keydown', function (event) {
      if (event.isComposing) return;

      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (popup.hidden) {
          showOptions();
          if (activeIndex >= 0) return;
        }

        const last = list.children.length - 1;
        if (last < 0) return;
        const step = event.key === 'ArrowDown' ? 1 : -1;
        const start = activeIndex < 0 && step < 0 ? list.children.length : activeIndex;
        highlight(Math.max(0, Math.min(start + step, last)));
      } else if (!popup.hidden && event.key === 'Enter') {
        event.preventDefault();
        const active = list.children[activeIndex];
        if (active) choose(active);
      } else if (!popup.hidden && event.key === 'Escape') {
        event.preventDefault();
        close();
        input.select();
      }
    });

    toggle.addEventListener('mousedown', event => event.preventDefault());
    toggle.addEventListener('click', function () {
      input.focus();
      if (popup.hidden) {
        input.select();
        showOptions();
      } else {
        close();
      }
    });
    list.addEventListener('mousedown', function (event) {
      if (event.target.closest('[role="option"]')) event.preventDefault();
    });
    list.addEventListener('click', function (event) {
      const option = event.target.closest('[role="option"]');
      if (option) choose(option);
    });
    picker.addEventListener('focusout', function (event) {
      if (!picker.contains(event.relatedTarget)) close();
    });
    document.addEventListener('pointerdown', function (event) {
      if (!popup.hidden && !picker.contains(event.target)) close();
    });
    select.addEventListener('change', close);

    for (const attr of ['aria-invalid', 'aria-describedby']) {
      if (select.hasAttribute(attr)) input.setAttribute(attr, select.getAttribute(attr));
    }
    if (select.required) input.setAttribute('aria-required', 'true');
    Array.from(select.labels).forEach(label => { label.htmlFor = input.id; });
    close();
    native.hidden = true;
    combobox.hidden = false;
  });
}());
