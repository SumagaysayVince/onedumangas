(function () {
  'use strict';

  const input = document.getElementById('id_photo');
  const upload = document.querySelector('.guest-upload');
  const status = document.getElementById('guest-upload-status');

  function showSelectedFile() {
    status.textContent = input.files.length ? input.files[0].name : '';
    status.classList.remove('has-error');
  }

  input.addEventListener('change', showSelectedFile);

  upload.addEventListener('dragover', function (event) {
    if (!event.dataTransfer.types.includes('Files')) {
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = 'copy';
    upload.classList.add('is-dragging');
  });

  upload.addEventListener('dragleave', function () {
    upload.classList.remove('is-dragging');
  });

  upload.addEventListener('drop', function (event) {
    event.preventDefault();
    upload.classList.remove('is-dragging');

    const files = event.dataTransfer.files;
    const file = files[0];
    if (files.length !== 1 || (file.type && !file.type.startsWith('image/'))) {
      status.textContent = status.dataset.fileError;
      status.classList.add('has-error');
      return;
    }

    input.files = files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });

  input.classList.add('guest-upload-input');
  upload.hidden = false;
}());
