// "How it's built": the Source code switch. Off on every load. Turning it on shows the pointers to the code that sit
// after each statement; the text you were reading stays where it was on screen.
(() => {
  const sw = document.getElementById('srcsw');
  if (!sw) return;
  const root = document.documentElement;

  // the piece of text nearest the top of the reading area, so it can be kept in place when the layout grows
  const anchor = () => {
    const bar = document.querySelector('.secnav');
    const y = Math.max(bar ? bar.getBoundingClientRect().bottom : 0, 0) + 24;
    const main = document.getElementById('main');
    if (!main) return null;
    const x = main.getBoundingClientRect().left + Math.min(main.clientWidth / 2, 240);
    for (let dy = 0; dy < 240; dy += 24) {
      const el = document.elementFromPoint(x, y + dy);
      const block = el && el.closest('.sec__body > *, .sec__head, .hero > *');
      if (block) return block;
    }
    return null;
  };

  const set = on => {
    const el = anchor();
    const before = el ? el.getBoundingClientRect().top : 0;
    root.classList.toggle('show-src', on);
    sw.setAttribute('aria-checked', on ? 'true' : 'false');
    if (el) scrollBy({ top: el.getBoundingClientRect().top - before, behavior: 'instant' });
  };

  sw.addEventListener('click', () => set(sw.getAttribute('aria-checked') !== 'true'));
})();
