/* Mobile navigation for public pages. */
(function () {
  'use strict';
  const menu = document.getElementById('civic-navigation');
  const toggle = document.querySelector('.civic-menu-button');
  if (menu && toggle) {
    const setOpen = function (open) {
      menu.classList.toggle('is-open', open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? toggle.dataset.closeLabel : toggle.dataset.openLabel);
      toggle.innerHTML = open ? '<i class="ti ti-x" aria-hidden="true"></i>' : '<i class="ti ti-menu-2" aria-hidden="true"></i>';
    };
    toggle.addEventListener('click', function (event) {
      const open = toggle.getAttribute('aria-expanded') !== 'true';
      setOpen(open);
      if (open && event.detail === 0) menu.querySelector('a[href]')?.focus();
    });
    menu.addEventListener('click', function (event) { if (event.target.closest('a')) setOpen(false); });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && toggle.getAttribute('aria-expanded') === 'true') {
        setOpen(false);
        toggle.focus();
      }
    });
    document.addEventListener('click', function (event) {
      if (!menu.contains(event.target) && !toggle.contains(event.target)) setOpen(false);
    });
    window.matchMedia('(max-width:950px)').addEventListener('change', function () { setOpen(false); });
  }
}());
