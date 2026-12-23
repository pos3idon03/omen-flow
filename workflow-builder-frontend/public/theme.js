// Runs before the page is drawn, so that a dark page never flashes white. src/theme/theme.ts does the rest.
(function () {
  var choice = null;
  try {
    choice = localStorage.getItem('omen-theme');
  } catch (e) {
    // No storage: follow the system.
  }
  var dark = choice === 'dark' || (choice !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
})();
