/* Cronopios Lab · consentimiento de cookies.
   Dos categorías, que se aceptan o rechazan por separado:
     «Análisis»   -> Google Analytics 4
     «Publicidad» -> píxel de Meta + Insight Tag de LinkedIn
   Cada servicio se carga SOLO si el visitante acepta su categoría.
   Antes de aceptar no se crea ningún script, petición ni cookie de Google, Meta o LinkedIn.
   La decisión se recuerda en este navegador (localStorage, sin cookies) y se puede cambiar
   desde el botón «Cookies» del pie de página. */
(function () {
  'use strict';

  /* ===================================================================
     ÚNICO LUGAR PARA CAMBIAR LOS ID. Mientras tengan el marcador (XXXX)
     el servicio NO se carga aunque el visitante acepte.
     =================================================================== */
  var IDS = {
    ga4: 'G-XXXXXXXXXX',          // Google Analytics 4 (ID de medición)
    meta: 'PIXEL_META_XXXX',      // ID del píxel de Meta
    linkedin: 'PARTNER_ID_XXXX'   // Partner ID del Insight Tag de LinkedIn
  };

  var URLS = {
    ga4: 'https://www.googletagmanager.com/gtag/js',
    meta: 'https://connect.facebook.net/en_US/fbevents.js',
    linkedin: 'https://snap.licdn.com/li.lms-analytics/insight.min.js'
  };

  var CLAVE = 'cronopios_cookies_v1';
  var cargado = { ga4: false, meta: false, linkedin: false };
  var memoria = null; // si el navegador no deja usar localStorage

  function listo(id) { return typeof id === 'string' && id !== '' && !/X{4}/.test(id); }

  function leer() {
    try {
      var t = window.localStorage.getItem(CLAVE);
      if (!t) return memoria;
      var d = JSON.parse(t);
      if (d && typeof d.analisis === 'boolean' && typeof d.publicidad === 'boolean') return d;
    } catch (e) { return memoria; }
    return null;
  }
  function guardar(d) {
    memoria = d;
    try { window.localStorage.setItem(CLAVE, JSON.stringify(d)); } catch (e) { /* sin almacenamiento: se vuelve a preguntar */ }
  }

  function script(src) {
    var s = document.createElement('script');
    s.async = true; s.src = src;
    document.head.appendChild(s);
  }

  function cargarGA4() {
    if (cargado.ga4 || !listo(IDS.ga4)) return;
    cargado.ga4 = true;
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    window.gtag('js', new Date());
    window.gtag('config', IDS.ga4);
    script(URLS.ga4 + '?id=' + encodeURIComponent(IDS.ga4));
  }

  function cargarMeta() {
    if (cargado.meta || !listo(IDS.meta)) return;
    cargado.meta = true;
    var f = window.fbq = function () { f.callMethod ? f.callMethod.apply(f, arguments) : f.queue.push(arguments); };
    if (!window._fbq) window._fbq = f;
    f.push = f; f.loaded = true; f.version = '2.0'; f.queue = [];
    script(URLS.meta);
    window.fbq('init', IDS.meta);
    window.fbq('track', 'PageView');
  }

  function cargarLinkedIn() {
    if (cargado.linkedin || !listo(IDS.linkedin)) return;
    cargado.linkedin = true;
    window._linkedin_partner_id = IDS.linkedin;
    window._linkedin_data_partner_ids = (window._linkedin_data_partner_ids || []).concat([IDS.linkedin]);
    script(URLS.linkedin);
  }

  function aplicar(d) {
    if (d.analisis) cargarGA4();
    if (d.publicidad) { cargarMeta(); cargarLinkedIn(); }
  }

  /* Borra las cookies de estos servicios que hayan quedado en el sitio (las de los dominios de
     Google, Meta y LinkedIn las borra el navegador del visitante). */
  function borrarCookies() {
    var host = location.hostname.split('.');
    var dominios = ['', location.hostname];
    for (var i = 1; i < host.length - 1; i++) dominios.push('.' + host.slice(i).join('.'));
    document.cookie.split(';').forEach(function (c) {
      var n = c.split('=')[0].trim();
      if (!/^(_ga|_gid|_gat|_gcl|_fbp|_fbc|fr$|li_|bcookie|bscookie|lidc|UserMatchHistory|AnalyticsSyncHistory)/.test(n)) return;
      dominios.forEach(function (dom) {
        document.cookie = n + '=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/' + (dom ? '; domain=' + dom : '');
      });
    });
  }

  /* ---------- Aviso ---------- */
  var caja = null;

  function construir() {
    caja = document.createElement('div');
    caja.id = 'cr-ck';
    caja.hidden = true;
    caja.innerHTML =
      '<div class="cr-ck-in" role="dialog" aria-labelledby="cr-ck-t">' +
      '<h2 id="cr-ck-t">Cookies</h2>' +
      '<p>Usamos cookies solo si tú lo permites. Puedes aceptar o rechazar cada categoría por separado; el sitio funciona igual si las rechazas. ' +
      'Más información en la <a href="/privacidad">política de privacidad</a>.</p>' +
      '<div class="cr-ck-cat"><input type="checkbox" id="cr-ck-a"><label for="cr-ck-a"><b>Análisis</b>' +
      '<span>Google Analytics 4: cómo se usa el sitio (páginas, tiempo, origen de la visita).</span></label></div>' +
      '<div class="cr-ck-cat"><input type="checkbox" id="cr-ck-p"><label for="cr-ck-p"><b>Publicidad</b>' +
      '<span>Píxel de Meta e Insight Tag de LinkedIn: medir qué visitas llegan desde nuestros anuncios.</span></label></div>' +
      '<div class="cr-ck-bt">' +
      '<button type="button" data-cr="no">Rechazar todo</button>' +
      '<button type="button" data-cr="guardar">Guardar mi elección</button>' +
      '<button type="button" class="fill" data-cr="si">Aceptar todo</button>' +
      '</div></div>';
    document.body.appendChild(caja);
    caja.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('button[data-cr]') : null;
      if (!b) return;
      var q = b.getAttribute('data-cr');
      var d = { analisis: false, publicidad: false, fecha: new Date().toISOString().slice(0, 10) };
      if (q === 'si') { d.analisis = true; d.publicidad = true; }
      if (q === 'guardar') {
        d.analisis = document.getElementById('cr-ck-a').checked;
        d.publicidad = document.getElementById('cr-ck-p').checked;
      }
      decidir(d);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !caja.hidden && leer()) caja.hidden = true;
    });
  }

  function mostrar() {
    var d = leer() || { analisis: false, publicidad: false };
    document.getElementById('cr-ck-a').checked = d.analisis;
    document.getElementById('cr-ck-p').checked = d.publicidad;
    caja.hidden = false;
    var primero = caja.querySelector('button[data-cr="no"]');
    if (primero) primero.focus();
  }

  function decidir(nueva) {
    var antes = leer();
    guardar(nueva);
    caja.hidden = true;
    var retira = antes && ((antes.analisis && !nueva.analisis) || (antes.publicidad && !nueva.publicidad));
    if (retira) {
      // Un script ya cargado no se puede "descargar": se borran sus cookies y se recarga sin él.
      borrarCookies();
      location.reload();
      return;
    }
    aplicar(nueva);
  }

  function iniciar() {
    construir();
    var d = leer();
    if (d) aplicar(d); else mostrar();
    document.addEventListener('click', function (e) {
      var a = e.target.closest ? e.target.closest('[data-cr-cookies]') : null;
      if (a) { e.preventDefault(); mostrar(); }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar); else iniciar();
})();
