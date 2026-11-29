// "How it was tuned": light up the section pill for the part of the page on screen, and keep it in view in the pill row.
(() => {
  const bar = document.querySelector('.secnav');
  const row = document.getElementById('secnav');
  if (!bar || !row) return;
  const links = [...row.querySelectorAll('a[href^="#"]')];
  const sections = links.map(a => document.getElementById(a.hash.slice(1))).filter(Boolean);
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  let current = null;

  const show = id => {
    if (id === current) return;
    current = id;
    for (const a of links) {
      if (a.hash === '#' + id) a.setAttribute('aria-current', 'true');
      else a.removeAttribute('aria-current');
    }
    const a = links.find(l => l.hash === '#' + id);
    if (!a) return;
    const left = a.offsetLeft - (row.clientWidth - a.offsetWidth) / 2;
    row.scrollTo({ left: Math.max(0, left), behavior: calm.matches ? 'auto' : 'smooth' });
  };

  const update = () => {
    const line = bar.getBoundingClientRect().bottom + 90;
    let id = null;
    for (const s of sections) if (s.getBoundingClientRect().top <= line) id = s.id;
    const end = innerHeight + scrollY >= document.documentElement.scrollHeight - 4;
    if (end && sections.length) id = sections[sections.length - 1].id;
    show(id);
  };

  let queued = false;
  const onScroll = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; update(); });
  };
  // fade the row's edge only when the pills don't all fit
  const fit = () => row.classList.toggle('is-over', row.scrollWidth > row.clientWidth + 2);
  addEventListener('scroll', onScroll, { passive: true });
  addEventListener('resize', () => { fit(); onScroll(); });
  if (document.fonts) document.fonts.ready.then(fit);
  fit();
  update();
})();
