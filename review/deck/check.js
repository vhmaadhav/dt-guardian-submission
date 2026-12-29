const errors = [];
for (const page of document.querySelectorAll('section')) {
  const box = page.getBoundingClientRect();
  const record = message => errors.push(page.id + ' ' + message);
  for (const node of page.querySelectorAll('header,main,footer,h1,h2,h3,p,td,th,figure,svg,.job,.flow')) {
    const b = node.getBoundingClientRect();
    if (b.left < box.left-1 || b.right > box.right+1 || b.top < box.top-1 || b.bottom > box.bottom+1)
      record('outside bounds ' + node.tagName);
    if (node instanceof HTMLElement && node.clientWidth+1 < node.scrollWidth)
      record('width ' + node.tagName + ' ' + node.innerText.slice(0,60));
  }
  const footer = page.querySelector('footer');
  if (footer && footer.getBoundingClientRect().bottom > box.bottom-21) record('footer out of margin');
  for(const row of page.querySelectorAll('.split,.two,.job,.hero,.bar,.flow')) {
    const cells = [...row.children].map(x => x.getBoundingClientRect());
    for(let i=1; i<cells.length; i++) if(cells[i].left < cells[i-1].right-1) record('overlap ' + row.className);
  }
  for(const title of page.querySelectorAll('h1,h2,h3')) if(title.innerText.trim().endsWith('.'))
    record('heading punctuation');
}
document.title='CHECK'+JSON.stringify(errors);
