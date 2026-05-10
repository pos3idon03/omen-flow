(function () {
  "use strict";

  var DISMISS_TIMEOUT_MS = 15000;
  var DEBOUNCE_MS = 80;
  var start = Date.now();
  var scheduled = 0;
  var done = false;
  var observer = null;

  // -----------------------------------------------------------------------
  // 1. Well-known CMP selectors (ID / class based — language-agnostic)
  // -----------------------------------------------------------------------
  var ACCEPT_SELECTORS = [
    // OneTrust
    "#onetrust-accept-btn-handler",
    "button#onetrust-accept-btn-handler",
    "#accept-recommended-btn-handler",

    // Cookiebot
    "#CybotCookiebotDialogBodyButtonAccept",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",

    // TrustArc
    ".trustarc-acceptall-btn",
    "#truste-consent-buttons .trustarc-acceptall-btn",

    // Usercentrics
    '[data-testid="uc-accept-all-button"]',
    '[data-testid="uc-accept-all-banner"]',

    // Didomi
    "#didomi-notice-agree-button",

    // Quantcast
    ".qc-cmp2-summary-buttons button[mode='primary']",

    // Cookie Consent (Osano / Insites)
    ".cc-compliance .cc-btn.cc-allow",
    ".cc-compliance .cc-dismiss",

    // Cookie Law Info (WordPress plugin)
    "#cookie-law-info-bar .cli_action_button.cli-plugin-main-button",

    ".js-cookie-consent-agree",

    // Generic ID / class patterns
    "#gdpr-banner-accept",
    "#gdpr-cookie-accept",
    "#cookie-accept-all",
    "#cookieAcceptAll",
    "#accept-cookies",
    "#acceptCookies",
    "#btn-accept-cookies",
    "#allow-all-cookies",
    ".cookie-accept-all",
    ".accept-cookies-button",
    'button[data-cookie-accept="true"]',
    'button[data-action="accept-cookies"]',

    // Klaro
    ".klaro .cm-btn-accept",
    ".klaro .cm-btn-accept-all",

    // Complianz (WordPress)
    ".cmplz-accept",
    "#cmplz-cookiebanner-container .cmplz-btn.cmplz-accept",

    // Borlabs Cookie (WordPress)
    "#BorlabsCookieBoxWrap .BorlabsCookie ._brlbs-btn-accept-all",

    // Iubenda
    ".iubenda-cs-accept-btn",

    // Termly
    '[data-tid="banner-accept"]',

    // SP Consent (SourcePoint)
    'button[title="Accept"]',
    'button[title="Accept All"]',
    'button[title="ACCEPT ALL"]',

    // Common data-attribute patterns
    '[data-action="accept"]',
    '[data-role="accept-all"]',
    '[data-cookieconsent="accept"]',
  ];

  // -----------------------------------------------------------------------
  // 2. Container selectors — overlay / banner wrappers
  // -----------------------------------------------------------------------
  var CONTAINER_SELECTOR =
    "#onetrust-banner-sdk, #CybotCookiebotDialog, .CybotEdge, " +
    "#truste-consent-content, #truste-consent-track, #consent-banner, " +
    "#didomi-popup, #didomi-notice, .qc-cmp2-container, #cc-main, .cc-window, " +
    "#cookie-law-info-bar, .klaro, #cmplz-cookiebanner-container, " +
    "#BorlabsCookieBoxWrap, #iubenda-cs-banner, " +
    '[id*="cookie" i], [class*="cookie-banner" i], ' +
    '[class*="cookie-consent" i], [id*="consent" i], ' +
    '[class*="consent-banner" i], [class*="gdpr" i], ' +
    '[class*="cmp-banner" i], [class*="privacy-banner" i], ' +
    '[class*="cookie-notice" i], [class*="cookie-popup" i], ' +
    '[class*="cookie-modal" i], [class*="consent-modal" i], ' +
    '[class*="consent-popup" i], [class*="cookie-wall" i], ' +
    '[role="dialog"][class*="cookie" i], ' +
    '[role="dialog"][class*="consent" i], ' +
    '[role="dialog"][class*="privacy" i], ' +
    '[role="alertdialog"][class*="cookie" i]';

  // -----------------------------------------------------------------------
  // 3. Multi-language accept button text patterns
  //
  //    Covers: English, German, Dutch, French, Spanish, Italian, Portuguese,
  //    Greek, Turkish, Polish, Czech, Romanian, Hungarian, Swedish, Norwegian,
  //    Danish, Finnish, Croatian, Serbian, Bulgarian, Slovak, Slovenian,
  //    Lithuanian, Latvian, Estonian, Ukrainian, Russian, Arabic, Japanese,
  //    Chinese, Korean, Thai, Indonesian, Malay, Hindi, Hebrew
  // -----------------------------------------------------------------------
  var TEXT_RE = new RegExp(
    "^(" +
      // English
      "accept(\\s+all(\\s+cookies)?)?|accept\\s+cookies|" +
      "agree(\\s+all)?|i\\s+agree|allow(\\s+all(\\s+cookies)?)?|" +
      "ok(ay)?|got\\s+it|consent|continue|understood|" +
      // German
      "zustimmen|alle\\s+akzeptieren|akzeptieren|einverstanden|" +
      "alle\\s+cookies\\s+akzeptieren|" +
      // Dutch
      "accepteren|alles\\s+accepteren|akkoord|alle\\s+cookies\\s+accepteren|" +
      // French
      "j['\u2019]accepte(\\s+tout)?|accepter(\\s+tout)?|tout\\s+accepter|" +
      "continuer|autoriser|" +
      // Spanish
      "aceptar(\\s+todo(s)?)?|acepto|aceptar\\s+cookies|de\\s+acuerdo|" +
      // Italian
      "accetta(\\s+tutto)?|accetto|accetta\\s+tutti|" +
      // Portuguese
      "aceitar(\\s+tudo)?|aceito|concordo|aceitar\\s+todos|" +
      // Greek (accented + unaccented forms for uppercase compatibility)
      "\u03C3\u03C5\u03BC\u03C6\u03C9\u03BD[\u03CE\u03C9]|\u03B1\u03C0\u03BF\u03B4\u03BF\u03C7[\u03AE\u03B7](\\s+[\u03CC\u03BF]\u03BB\u03C9\u03BD)?|" +
      "\u03B1\u03C0\u03BF\u03B4[\u03AD\u03B5]\u03C7\u03BF\u03BC\u03B1\u03B9|" +
      "\u03B1\u03C0\u03BF\u03B4\u03BF\u03C7[\u03AE\u03B7]\\s+cookies|" +
      "\u03C3\u03C5\u03BD\u03B1\u03B9\u03BD[\u03CE\u03C9]|" +
      "\u03B5\u03BD\u03C4[\u03AC\u03B1]\u03BE\u03B5\u03B9|" +
      // Turkish
      "kabul(\\s+et(mek)?)?|kabul\\s+ediyorum|t[\u00FC\u0075]m[\u00FC\u0075](n[\u00FC\u0075])?\\s+kabul\\s+et|" +
      "onayla|tamam|" +
      // Polish
      "akceptuj(\u0119)?|zaakceptuj(\\s+wszystkie)?|zgadzam\\s+si\u0119|" +
      "zgoda|akceptuj\\s+wszystkie|" +
      // Czech
      "p\u0159ijmout(\\s+v\u0161e)?|souhlasím|akceptovat(\\s+v\u0161e)?|" +
      // Romanian
      "accept(\u0103)?(\\s+tot(ul)?)?|sunt\\s+de\\s+acord|" +
      // Hungarian
      "elfogad(om)?(\\s+mind(ent)?)?|\u00F6sszes\\s+elfogad\u00E1sa|" +
      // Swedish
      "acceptera(\\s+alla)?|godk\u00E4nn(\\s+alla)?|jag\\s+godk\u00E4nner|" +
      // Norwegian
      "godta(\\s+alle)?|aksepter(\\s+alle)?|jeg\\s+godtar|" +
      // Danish
      "accepter(\\s+alle)?|godkend(\\s+alle)?|" +
      // Finnish
      "hyv\u00E4ksy(\\s+kaikki)?|hyv\u00E4ksyn|salli\\s+kaikki|" +
      // Croatian / Serbian
      "prihva(ti|tam|ćam)(\\s+sve)?|slažem\\s+se|" +
      // Bulgarian
      "\u043F\u0440\u0438\u0435\u043C\u0430\u043C(\\s+\u0432\u0441\u0438\u0447\u043A\u0438)?|" +
      "\u0441\u044A\u0433\u043B\u0430\u0441\u0435\u043D(\\s+\u0441\u044A\u043C)?|" +
      // Slovak
      "prijať(\\s+v\u0161etky)?|s\u00FAhlas\u00EDm|" +
      // Slovenian
      "sprejmi(\\s+vse)?|strinjam\\s+se|" +
      // Lithuanian
      "priimti(\\s+visus)?|sutinku|" +
      // Latvian
      "pie\u0146emt(\\s+visus)?|piekr\u012Btu|" +
      // Estonian
      "n\u00F5ustun|luba\\s+k\u00F5ik|aktsepteeri|" +
      // Ukrainian
      "\u043F\u0440\u0438\u0439\u043D\u044F\u0442\u0438(\\s+\u0432\u0441\u0456)?|" +
      "\u0437\u0433\u043E\u0434\u0435\u043D|" +
      // Russian
      "\u043F\u0440\u0438\u043D\u044F\u0442\u044C(\\s+\u0432\u0441\u0435)?|" +
      "\u0441\u043E\u0433\u043B\u0430\u0441\u0435\u043D|\u0441\u043E\u0433\u043B\u0430\u0441\u0438\u0442\u044C\u0441\u044F|" +
      // Arabic
      "\u0642\u0628\u0648\u0644(\\s+\u0627\u0644\u0643\u0644)?|\u0645\u0648\u0627\u0641\u0642|" +
      // Japanese
      "\u540C\u610F(\\s*\u3059\u308B)?|\u627F\u8AFE|\u3059\u3079\u3066\u8A31\u53EF|" +
      // Chinese
      "\u540C\u610F|\u5168\u90E8\u63A5\u53D7|\u63A5\u53D7|" +
      // Korean
      "\uB3D9\uC758|\ubAAB\uB450\\s+\uD5C8\uC6A9|\uD5C8\uC6A9|\uC218\uB77D|" +
      // Thai
      "\u0E22\u0E2D\u0E21\u0E23\u0E31\u0E1A|\u0E22\u0E2D\u0E21\u0E23\u0E31\u0E1A\u0E17\u0E31\u0E49\u0E07\u0E2B\u0E21\u0E14|" +
      // Indonesian / Malay
      "terima(\\s+semua)?|setuju|saya\\s+setuju" +
    ")\\s*$",
    "iu"
  );

  // -----------------------------------------------------------------------
  // 4. Helpers
  // -----------------------------------------------------------------------

  function isVisible(el) {
    if (!el) return false;
    var rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) return false;
    var st = window.getComputedStyle(el);
    return (
      st.visibility !== "hidden" &&
      st.display !== "none" &&
      parseFloat(st.opacity) > 0
    );
  }

  function cleanup() {
    done = true;
    if (observer) {
      observer.disconnect();
      observer = null;
    }
  }

  // -----------------------------------------------------------------------
  // 5. Overlay heuristic — detect full-screen backdrop overlays and find
  //    the primary action button inside them even when no known CMP
  //    selector matches.  Targets fixed/sticky overlays covering >40% of
  //    the viewport that contain a small number of buttons.
  // -----------------------------------------------------------------------
  function tryOverlayHeuristic() {
    var vw = window.innerWidth;
    var vh = window.innerHeight;
    if (!vw || !vh) return false;

    var candidates = document.querySelectorAll(
      '[role="dialog"], [role="alertdialog"], [aria-modal="true"], ' +
      ".modal, .overlay, .popup, " +
      '[class*="modal" i], [class*="overlay" i], [class*="popup" i], ' +
      '[class*="dialog" i], [class*="banner" i]'
    );

    for (var i = 0; i < candidates.length; i++) {
      var c = candidates[i];
      if (!isVisible(c)) continue;
      var r = c.getBoundingClientRect();
      var coverage = (r.width * r.height) / (vw * vh);
      if (coverage < 0.15) continue;

      var btns = c.querySelectorAll(
        'button, [role="button"], a.btn, a.button, ' +
        'input[type="button"], input[type="submit"]'
      );
      var visibleBtns = [];
      for (var j = 0; j < btns.length; j++) {
        if (isVisible(btns[j])) visibleBtns.push(btns[j]);
      }
      if (visibleBtns.length < 1 || visibleBtns.length > 6) continue;

      for (var k = 0; k < visibleBtns.length; k++) {
        var txt = (visibleBtns[k].textContent || visibleBtns[k].value || "")
          .replace(/\s+/g, " ")
          .trim();
        if (txt.length < 2 || txt.length > 80) continue;
        if (TEXT_RE.test(txt)) {
          try {
            visibleBtns[k].click();
            return true;
          } catch (_) {}
        }
      }
    }
    return false;
  }

  // -----------------------------------------------------------------------
  // 6. Main dismiss logic
  // -----------------------------------------------------------------------
  function tryDismiss() {
    if (done) return;
    if (Date.now() - start > DISMISS_TIMEOUT_MS) {
      cleanup();
      return;
    }

    var i, el;
    for (i = 0; i < ACCEPT_SELECTORS.length; i++) {
      try {
        el = document.querySelector(ACCEPT_SELECTORS[i]);
        if (el && isVisible(el) && typeof el.click === "function") {
          el.click();
          cleanup();
          return;
        }
      } catch (_) {}
    }

    var roots;
    try {
      roots = document.querySelectorAll(CONTAINER_SELECTOR);
    } catch (_) {
      roots = [];
    }

    for (i = 0; i < roots.length; i++) {
      if (!isVisible(roots[i])) continue;
      var buttons = roots[i].querySelectorAll(
        'button, [role="button"], a.btn, a.button, input[type="button"], input[type="submit"]'
      );
      for (var j = 0; j < buttons.length; j++) {
        el = buttons[j];
        if (!isVisible(el)) continue;
        var text = (el.textContent || el.value || "").replace(/\s+/g, " ").trim();
        if (text.length < 2 || text.length > 80) continue;
        if (TEXT_RE.test(text)) {
          try {
            el.click();
            cleanup();
            return;
          } catch (_) {}
        }
      }
    }

    if (tryOverlayHeuristic()) {
      cleanup();
      return;
    }
  }

  // -----------------------------------------------------------------------
  // 7. Bootstrap — immediate check + MutationObserver
  // -----------------------------------------------------------------------
  function scheduleCheck() {
    if (done || scheduled) return;
    scheduled = 1;
    setTimeout(function () {
      scheduled = 0;
      tryDismiss();
    }, DEBOUNCE_MS);
  }

  try {
    tryDismiss();
  } catch (_) {}

  if (!done) {
    try {
      observer = new MutationObserver(scheduleCheck);
      observer.observe(document.documentElement, {
        childList: true,
        subtree: true,
        attributes: true,
      });
    } catch (_) {}

    setTimeout(cleanup, DISMISS_TIMEOUT_MS);
  }
})();
