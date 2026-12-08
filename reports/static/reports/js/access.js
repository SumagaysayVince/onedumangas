document.querySelectorAll('.access-password-toggle').forEach(function (button) {
  const input = document.getElementById(button.getAttribute('aria-controls'));
  input.spellcheck = false;
  input.autocapitalize = 'off';
  input.setAttribute('autocorrect', 'off');

  button.addEventListener('click', function () {
    const reveal = input.type === 'password';
    input.type = reveal ? 'text' : 'password';
    const label = reveal ? button.dataset.hideLabel : button.dataset.showLabel;
    button.setAttribute('aria-label', label);
    button.title = label;
  });

  button.hidden = false;
});
