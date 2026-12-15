const TABS = [['/tds-challans','01','TDS challans'], ['/clients/tds','★','Client master'], ['/settings','⚙','Settings']];

function topNav(active){
  const tab = (href, num, title, on) => `<a class="${on ? 'on' : ''}" href="${href}"><small>${num}</small>${title}</a>`;
  document.body.insertAdjacentHTML('afterbegin', `
    <div class="itnav">
      <a class="itbrand" href="/"><span>IT</span> Compliance Suite</a>
      <div class="ittabs">${tab('/', '⌂', 'Home', active === 'home')}
        ${TABS.map(([href, num, title]) => tab(href, num, title, href === '/' + active)).join('')}</div>
      <div class="itmeta">${new Date().toLocaleDateString('en-GB', {day:'2-digit', month:'short', year:'numeric'}).toUpperCase()}</div>
    </div>`);
}
