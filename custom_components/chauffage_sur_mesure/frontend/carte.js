/*
 * Carte du tableau de bord « Chauffage intelligent sur mesure » (v2, version 0.6.0).
 *
 * Composant web sans dépendance, chargé automatiquement par l'intégration sur
 * tous les tableaux de bord. Trois vues, une seule configuration :
 *
 *   type: custom:chauffage-sur-mesure-carte
 *   titre: Chauffage
 *   vue: sections            # sections | frise | liste
 *   entete:
 *     style: degrade         # degrade | sobre | aucun
 *     elements: [mode, resume, moyenne, exterieur, tempo, saison, presence, solaire, gain, cumulus, stock, arret]
 *   tuile: { flamme: true, consigne: true, prochaine: true, raison: false, jauge: true }
 *   frise: { periode: aujourdhui }   # aujourdhui | 24h | demain
 *   autres: true             # section « Autres » pour les chauffages non placés
 *   sections:
 *     - titre: Rez-de-chaussée
 *       moyenne: true
 *       replie: false
 *       chauffages:
 *         - climate.poele_salon
 *         - entity: climate.radiateur_salon_1
 *           nom: Radiateur salon
 *
 * Sans « sections », tous les chauffages gérés sont dans une seule section.
 * Anciennes options reprises : chauffages (liste), afficher_raison, afficher_prochaine.
 *
 * Données : commande WebSocket « chauffage_sur_mesure/carte » (lecture seule,
 * tout utilisateur connecté) ; la frise lit en plus l'historique de Home
 * Assistant (attribut hvac_action des thermostats, état des relais).
 * Actions : services de l'intégration, avec l'utilisateur connecté.
 * Couleurs : variables du thème Home Assistant, plus les teintes chaudes de la carte.
 * Configuration visuelle : éditeur « chauffage-sur-mesure-carte-editeur » (crayon).
 */

const VERSION_CARTE = "0.25.0";

/**
 * 0.25.0 : nouvelle version installée alors que le navigateur garde l'ancien fichier en cache.
 * La page n'est jamais rechargée d'office (on perdrait ce que l'utilisateur est en train de
 * faire, par exemple un tableau de bord en cours de modification) : un avis avec un bouton
 * « Recharger » est affiché, et la page n'est rechargée que si l'utilisateur le choisit.
 */
function rechargerPage() {
  // Point d'accroche pour les tests (jsdom ne sait pas recharger une page)
  (window.chauffageSurMesureRecharger || (() => window.location.reload()))();
}
/**
 * 0.21.0 : multilingue. Le français est la langue source et le texte français sert de clé :
 * tr("Arrêt") renvoie la traduction lue dans frontend/langues/<langue>.json
 * ({"texte français": "traduction"}), ou le texte français s'il manque. Les paramètres
 * s'écrivent {nom} : tr("Invité : encore {duree}", { duree }). n_() marque un texte traduit plus
 * tard (tables de libellés) ; traduit() et traduitPaires() renvoient une vue traduite d'une table.
 * La langue est celle de l'utilisateur dans Home Assistant (anglais si elle n'est pas proposée).
 * Les catalogues sont chargés une fois par page et partagés par la carte et le panneau.
 */
const LANGUES = ["fr", "en", "de", "nl", "es", "it"];
const TEXTES = (window.__chauffageSurMesureTextes ??= { langue: "fr", locale: "fr-FR", catalogues: {} });

function langueDe(hass) {
  const brute = String(hass?.locale?.language || hass?.language || "fr");
  const code = brute.toLowerCase().split(/[-_]/)[0];
  return { langue: LANGUES.includes(code) ? code : "en", locale: brute };
}

/** Charge le catalogue de la langue de l'utilisateur ; renvoie true si la langue a changé. */
async function chargerLangue(hass, version) {
  const { langue, locale } = langueDe(hass);
  if (langue !== "fr" && !TEXTES.catalogues[langue]) {
    TEXTES.catalogues[langue] = fetch(`/chauffage_sur_mesure_static/langues/${langue}.json?v=${version}`)
      .then((r) => (r.ok ? r.json() : {}))
      .catch(() => ({}));
  }
  const catalogue = langue === "fr" ? {} : await TEXTES.catalogues[langue];
  const change = TEXTES.langue !== langue;
  Object.assign(TEXTES, { langue, locale, catalogue });
  return change;
}

function tr(texte, params) {
  let s = (TEXTES.langue !== "fr" && TEXTES.catalogue?.[texte]) || texte;
  if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m));
  return s;
}
const n_ = (texte) => texte;
const LOCALE = () => TEXTES.locale || "fr-FR";

/** Vue traduite d'une table { clé: "libellé" } (lecture seule). */
function traduit(table) {
  return new Proxy(table, { get: (cible, cle) => (typeof cible[cle] === "string" ? tr(cible[cle]) : cible[cle]) });
}

/** Vue traduite d'une liste de paires [clé, "libellé"] : seul le libellé est traduit. */
function traduitPaires(liste) {
  return new Proxy(liste, {
    get: (cible, cle) => {
      const v = cible[cle];
      return Array.isArray(v) && typeof v[1] === "string" ? [v[0], tr(v[1]), ...v.slice(2)] : v;
    },
  });
}
const DOMAINE = "chauffage_sur_mesure";

const LIBELLES_EFFECTIFS = traduit({ arret: n_("Arrêt"), absent: n_("Absent"), present: n_("Présent") });
const LIBELLES_MODES = traduit({ automatique: n_("Automatique"), present_force: n_("Présent forcé"), invite: n_("Invité"), arret: n_("Arrêt") });
const LIBELLES_TEMPO = traduit({ bleu: n_("Bleu"), blanc: n_("Blanc"), rouge: n_("Rouge") });
const COULEURS_TEMPO = { bleu: "#3E7BFA", blanc: "#E8EAED", rouge: "#E5484D" };
const LIBELLES_SAISONS = traduit({ winter: n_("Hiver"), spring: n_("Printemps"), summer: n_("Été"), autumn: n_("Automne") });
const ELEMENTS_ENTETE = traduitPaires([
  ["mode", n_("Mode + sélecteur")], ["resume", n_("Résumé « x sur y chauffent »")], ["moyenne", n_("Température moyenne")],
  ["exterieur", n_("Température extérieure")], ["tempo", n_("Tempo couleur / HC-HP")], ["saison", n_("Saison")],
  ["presence", n_("Présence")], ["solaire", n_("Surplus solaire")], ["cumulus", n_("Cumulus")], ["stock", n_("Stock (pellets, fuel)")], ["gain", n_("Gain solaire du jour")], ["arret", n_("Bouton Arrêt")],
]);
const OPTIONS_TUILE = traduitPaires([["flamme", n_("Flamme animée")], ["consigne", n_("Consigne")], ["prochaine", n_("Prochaine consigne")], ["raison", n_("Raison")], ["jauge", n_("Jauge de température")]]);
const VUES = traduitPaires([["sections", n_("Sections (tuiles)")], ["frise", n_("Frise de la journée")], ["liste", n_("Liste compacte")], ["couts", n_("Coûts (histogramme)")], ["automate", n_("Automate (armoire à relais)")]]);

/**
 * Vue « automate » (0.17.0) : une armoire à relais. Chaque chauffage est une ligne de courant
 * qui traverse, dans l'ordre des priorités de la décision, un contact par condition ; le premier
 * contact ouvert coupe la ligne. Chaque contact est un lien vers le réglage correspondant du
 * panneau. Contacts : [étape de la décision, libellé].
 */
const CONTACTS = traduitPaires([["mode", n_("Mode")], ["fenetre", n_("Fenêtre")], ["service", n_("Service")], ["planning", n_("Planning")],
  ["tempo", n_("Tempo")], ["exterieur", n_("Extérieur")], ["saison", n_("Saison")], ["plage", n_("Plage")]]);
const AIGUILLAGE = traduit({ invite: n_("Invité"), absent: n_("Absent"), manuel: n_("Manuel"), consigne: n_("Planning") });
const VOYANTS = { mode: "#D9483B", fenetre: "#D9483B", service: "#D9483B", planning: "#D9483B",
  tempo: "#E8833A", exterieur: "#E8833A", saison: "#E8833A", plage: "#E8833A",
  manuel: "#F2B33D", invite: "#6FA8DC", absent: "#6FA8DC", consigne: "#6FCF7A" };
const CHEMIN_PANNEAU = "/chauffage-sur-mesure";
const PERIODES_COUTS = traduitPaires([["7j", n_("7 jours")], ["31j", n_("31 jours")], ["12m", n_("12 mois")]]);
// Couleurs des postes de coût (vue « Coûts ») ; les stocks prennent les teintes suivantes
// 0.16.11 : électricité du chauffage en framboise (l'orange se confondait avec le brun des pellets)
const COULEURS_POSTES = { chauffage: "#E5487A", auxiliaire: "#E0B341", hc: "#5B8DEF", force: "#9B6BDF", solaire: "#3DBE7A" };
const COULEURS_STOCKS = ["#A0673A", "#C9A227", "#8E6BD8"];
const PERIODES = traduitPaires([["aujourdhui", n_("Aujourd'hui")], ["24h", n_("24 h glissantes")], ["demain", n_("Demain (prévu)")]]);

/** Configuration complète : valeurs par défaut + configuration de l'utilisateur. */
function normaliserConfig(config = {}) {
  const c = JSON.parse(JSON.stringify(config || {})); // copie profonde (structuredClone absent de certains navigateurs)
  c.vue = ["sections", "frise", "liste", "couts", "automate"].includes(c.vue) ? c.vue : "sections";
  // 0.17.1 : chauffages (ou relais) masqués dans toutes les vues de cette carte
  c.exclus = Array.isArray(c.exclus) ? c.exclus.filter((x) => typeof x === "string" && x) : [];
  c.couts = { periode: "7j", ...(c.couts || {}) };
  c.entete = { style: "degrade", elements: ELEMENTS_ENTETE.map(([k]) => k), ...(c.entete || {}) };
  c.tuile = { flamme: true, consigne: true, prochaine: true, raison: false, jauge: true, ...(c.tuile || {}) };
  if (c.afficher_raison !== undefined) c.tuile.raison = !!c.afficher_raison;
  if (c.afficher_prochaine !== undefined) c.tuile.prochaine = !!c.afficher_prochaine;
  c.frise = { periode: "aujourdhui", ...(c.frise || {}) };
  c.autres = c.autres !== false;
  // Ancienne option « chauffages » : une seule section sans titre
  if (!c.sections && Array.isArray(c.chauffages)) c.sections = [{ titre: "", chauffages: c.chauffages }];
  c.sections = (c.sections || []).map((s) => ({
    titre: s.titre ?? "", moyenne: s.moyenne !== false, replie: !!s.replie,
    chauffages: (s.chauffages || []).map((x) => (typeof x === "string" ? { entity: x } : { ...x })),
  }));
  return c;
}

/** Échappe un texte pour l'insérer dans du HTML. */
function echapper(texte) {
  return String(texte ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

/** Nombre au format français (« 19,5 »). */
function nombre(valeur, decimales = 1) {
  return Number(valeur).toLocaleString(LOCALE(), { maximumFractionDigits: decimales });
}

/** Température lisible (« 19,5° ») ou tiret. */
/** Intersection de deux listes de périodes [début, fin] triées (0.18.7). */
function intersection(a, b) {
  const resultat = [];
  let i = 0, j = 0;
  while (i < a.length && j < b.length) {
    const debut = Math.max(a[i][0], b[j][0]), fin = Math.min(a[i][1], b[j][1]);
    if (fin > debut) resultat.push([debut, fin]);
    if (a[i][1] < b[j][1]) i++; else j++;
  }
  return resultat;
}

function degres(valeur) {
  if (valeur === null || valeur === undefined || Number.isNaN(Number(valeur))) return "—";
  return `${nombre(valeur)}°`;
}

/** Heure lisible (« 17:30 », précédée du jour si ce n'est pas aujourd'hui). */
function heure(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  const texte = date.toLocaleTimeString(LOCALE(), { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return texte;
  return `${date.toLocaleDateString(LOCALE(), { weekday: "short" })} ${texte}`;
}

/** Durée restante (« 1 h 25 min ») jusqu'à une date ISO. */
function restant(iso) {
  const minutes = Math.max(0, Math.round((new Date(iso) - Date.now()) / 60000));
  const h = Math.floor(minutes / 60);
  return h ? `${h} h ${String(minutes % 60).padStart(2, "0")} min` : `${minutes} min`;
}

/** Durée en heures et minutes (« 2 h 05 »). */
function duree(secondes) {
  const minutes = Math.round(secondes / 60);
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}

/** Teinte d'une consigne (frise) : bleu pour le frais, cuivre pour le chaud ; null = hors-gel. */
function teinte(t) {
  if (t === null || t === undefined || t <= 8) return null;
  return t >= 22 ? "#5A3324" : t >= 21 ? "#4F3428" : t >= 20 ? "#45372B" : t >= 19 ? "#2E3D5E" : t >= 17 ? "#28395C" : "#22304C";
}

class ChauffageSurMesureCarte extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._donnees = null;
    this._erreur = null;
    this._config = normaliserConfig();
    this._suivies = new Map();
    this._historique = null; // { cle, lu, periodes: {entity: [[debut, fin]]} }
    this._ouvertes = {}; // sections dépliées / repliées à la main
  }

  setConfig(config) {
    if (config.chauffages && !Array.isArray(config.chauffages)) throw new Error(tr("« chauffages » doit être une liste"));
    if (config.sections && !Array.isArray(config.sections)) throw new Error(tr("« sections » doit être une liste"));
    this._config = normaliserConfig(config);
    this._historique = null;
    this._afficher();
    if (this._hass && this._config.vue === "frise") this._lireHistorique();
    if (this._hass && this._config.vue === "couts") this._lireCouts(true);
  }

  static getStubConfig() {
    return { titre: "Chauffage", vue: "sections" };
  }

  static getConfigElement() {
    return document.createElement("chauffage-sur-mesure-carte-editeur");
  }

  getCardSize() {
    return 4 + (this._donnees?.chauffages?.length || 3);
  }

  set hass(hass) {
    const premier = !this._hass;
    this._hass = hass;
    if (premier) {
      this._lire();
      return;
    }
    for (const [entity_id, ancien] of this._suivies) {
      if (hass.states[entity_id] !== ancien) {
        this._planifierLecture();
        break;
      }
    }
  }

  connectedCallback() {
    this._minuteur = setInterval(() => this._lire(), 30000);
    if (this._hass) this._lire();
    // 0.18.5 : la vue automate se redessine à la largeur réelle de la carte
    if (window.ResizeObserver && !this._observateur) {
      this._observateur = new ResizeObserver(() => {
        const w = Math.round(this.getBoundingClientRect().width);
        if (this._config?.vue === "automate" && this._donnees && Math.abs(w - (this._largeurVue || 0)) > 30) {
          this._largeurVue = w;
          this._afficher();
        }
      });
    }
    this._observateur?.observe(this);
  }

  disconnectedCallback() {
    this._observateur?.disconnect();
    clearInterval(this._minuteur);
    clearTimeout(this._attente);
  }

  _planifierLecture() {
    clearTimeout(this._attente);
    this._attente = setTimeout(() => this._lire(), 500);
  }

  async _lire() {
    if (!this._hass) return;
    await chargerLangue(this._hass, VERSION_CARTE); // 0.21.0 : langue de l'utilisateur
    try {
      this._donnees = await this._hass.callWS({ type: `${DOMAINE}/carte` });
      this._erreur = null;
    } catch (erreur) {
      this._erreur = erreur?.message || tr("Intégration Chauffage intelligent sur mesure indisponible");
    }
    this._memoriserSuivies();
    if (this._config.vue === "frise") this._lireHistorique();
    if (this._config.vue === "couts") this._lireCouts();
    this._afficher();
  }

  /** Vue « Coûts » : historique par jour ou par mois (relu au plus toutes les 5 min). */
  /** Droits de l'utilisateur (0.19.0), donnés par la commande « carte ». */
  get _droits() {
    return this._donnees?.droits || { carte: true, modes: true, couts: true, panneau: !!this._hass?.user?.is_admin };
  }

  async _lireCouts(force = false) {
    const periode = this._config.couts.periode;
    if (!this._hass || this._lectureCouts) return;
    if (this._donnees && !this._droits.couts) return; // 0.19.0 : profil sans les coûts
    if (!force && this._couts?.periode === periode && Date.now() - this._coutsLu < 300000) return;
    this._lectureCouts = true;
    try {
      this._couts = await this._hass.callWS({ type: `${DOMAINE}/couts`, periode });
      this._coutsLu = Date.now();
    } catch (erreur) {
      this._couts = { erreur: erreur?.message || tr("Coûts indisponibles"), periode };
    } finally {
      this._lectureCouts = false;
    }
    this._afficher();
  }

  /** Histogramme empilé des coûts par poste ; gain solaire en barre verte sous l'axe. */
  _rendreCouts() {
    const periode = this._config.couts.periode;
    const choix = PERIODES_COUTS.map(([k, l]) => `<button type="button" class="mode ${k === periode ? "actif" : ""}" data-periode-couts="${k}" aria-pressed="${k === periode}">${l}</button>`).join("");
    const d = this._couts;
    const euros = (v) => `${Number(v).toLocaleString(LOCALE(), { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
    let contenu;
    if (!d || d.periode !== periode) contenu = `<div class="info">${tr("Chargement…")}</div>`;
    else if (d.erreur) contenu = `<div class="erreur">${echapper(d.erreur)}</div>`;
    else {
      const postes = d.postes.filter(([p]) => p !== "solaire");
      let iStock = 0;
      const couleurs = Object.fromEntries(postes.map(([p]) => [p, COULEURS_POSTES[p] || COULEURS_STOCKS[iStock++ % COULEURS_STOCKS.length]]));
      const hautMax = Math.max(0.01, ...d.barres.map((b) => postes.reduce((s, [p]) => s + (b[p] || 0), 0)));
      const basMax = Math.max(0, ...d.barres.map((b) => b.solaire || 0));
      const L = 640, H = 220, marge = 30, bas = basMax > 0 ? 50 : 0;
      // Même échelle en haut (coûts) et en bas (gain solaire), pour comparer les hauteurs
      const echelle = Math.min((H - marge - bas - 22) / hautMax, basMax > 0 ? bas / basMax : Infinity);
      const zero = H - marge - bas;
      const pas = (L - 10) / d.barres.length;
      const largeur = Math.max(3, pas * 0.68);
      // Montant affiché en haut (coût) et en bas (gain) de chaque barre : compact quand les
      // barres sont étroites (31 jours), avec le symbole € quand la place le permet.
      const serre = d.barres.length > 14;
      const montant = (v) => (serre
        ? Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: v >= 10 ? 0 : 1 })
        : euros(v));
      const nomCourt = (cle) => (cle.length === 7
        ? new Date(`${cle}-15T12:00:00`).toLocaleDateString(LOCALE(), { month: "short" })
        : new Date(`${cle}T12:00:00`).toLocaleDateString(LOCALE(), d.barres.length > 10 ? { day: "numeric" } : { weekday: "short", day: "numeric" }));
      const barres = d.barres.map((b, i) => {
        const x = 5 + i * pas + (pas - largeur) / 2;
        let y = zero;
        const empilées = postes.map(([p, nom]) => {
          const h = (b[p] || 0) * echelle;
          if (h <= 0) return "";
          y -= h;
          return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${largeur.toFixed(1)}" height="${h.toFixed(1)}" fill="${couleurs[p]}" rx="2"><title>${echapper(nomCourt(b.cle))} — ${echapper(nom)} : ${euros(b[p])}</title></rect>`;
        }).join("");
        const hs = Math.min(bas, (b.solaire || 0) * echelle);
        const solaire = hs > 0 ? `<rect x="${x.toFixed(1)}" y="${zero}" width="${largeur.toFixed(1)}" height="${hs.toFixed(1)}" fill="${COULEURS_POSTES.solaire}" rx="2"><title>${echapper(nomCourt(b.cle))} — ${tr("gain solaire")} : ${euros(b.solaire)} (${nombre(b.kwh?.solaire || 0)} kWh)</title></rect>` : "";
        const total = postes.reduce((s, [p]) => s + (b[p] || 0), 0);
        const milieu = (x + largeur / 2).toFixed(1);
        const valeurHaut = total > 0.005
          ? `<text class="montant" x="${milieu}" y="${(y - 4).toFixed(1)}" text-anchor="middle">${montant(total)}</text>` : "";
        const valeurBas = !serre && hs > 0 && (b.solaire || 0) >= 0.005
          ? `<text class="montant gain" x="${milieu}" y="${(zero + hs + 10).toFixed(1)}" text-anchor="middle">−${montant(b.solaire)}</text>` : "";
        const etiquette = d.barres.length <= 12 || i % Math.ceil(d.barres.length / 10) === 0 || i === d.barres.length - 1
          ? `<text x="${(x + largeur / 2).toFixed(1)}" y="${H - 8}" text-anchor="middle">${echapper(nomCourt(b.cle))}</text>` : "";
        return `<g><title>${echapper(nomCourt(b.cle))} : ${euros(total)}</title>${empilées}${solaire}${valeurHaut}${valeurBas}${etiquette}</g>`;
      }).join("");
      const ecart = d.total - d.total_precedent;
      const legende = [...postes.map(([p, nom]) => [couleurs[p], nom]), [COULEURS_POSTES.solaire, tr("Économie solaire et batterie (sous l'axe)")]]
        .map(([coul, nom]) => `<span><i style="background:${coul}"></i>${echapper(nom)}</span>`).join("");
      contenu = `<div class="couts-totaux">
          <div><strong>${euros(d.total)}</strong><span>${tr("coût réel sur la période")}</span></div>
          ${d.total_precedent
            ? `<div><strong class="${ecart > 0 ? "hausse" : "baisse"}">${ecart > 0 ? "+" : ""}${euros(ecart)}</strong><span>${tr("par rapport à la période précédente")}</span></div>`
            : `<div><strong>—</strong><span>${tr("pas encore d'historique pour la période précédente")}</span></div>`}
          <div><strong class="baisse">${euros(d.gain_solaire)}</strong><span>${tr("économisé grâce au solaire et à la batterie")}${d.sans_solaire != null ? ` (${tr("sans l'installation : {montant}", { montant: euros(d.sans_solaire) })})` : ""}</span></div>
        </div>
        <svg class="histogramme" viewBox="0 0 ${L} ${H}" role="img" aria-label="${periode === "12m" ? tr("Coûts par mois") : tr("Coûts par jour")}">
          <line x1="0" x2="${L}" y1="${zero}" y2="${zero}" class="axe"></line>${barres}
        </svg>
        <div class="legende">${legende}</div>`;
    }
    return `<section class="couts"><div class="frise-outils"><div class="modes" role="group" aria-label="${tr("Période")}">${choix}</div></div>${contenu}</section>`;
  }

  _memoriserSuivies() {
    this._suivies.clear();
    if (!this._hass) return;
    for (const entity_id of Object.keys(this._hass.states)) {
      if (entity_id.includes(`${DOMAINE}_`)) this._suivies.set(entity_id, this._hass.states[entity_id]);
    }
    for (const e of this._elements()) this._suivies.set(e.entity_id, this._hass.states[e.entity_id]);
  }

  // ----- Données -----------------------------------------------------------------------

  /** Chauffages et relais à durée quotidienne, sous une forme commune. */
  _elements() {
    const d = this._donnees;
    if (!d) return [];
    const liste = (d.chauffages || []).filter((c) => !this._config.exclus.includes(c.entity_id)).map((c) => {
      const raison = c.raison || "";
      // 0.21.0 : indicateur donné par le serveur (la raison est traduite) ; repli sur le texte français
      const cycle = c.cycle ?? /démarrage|cycle|arrêt du poêle|marche minimale|arrêt minimal/i.test(raison);
      // 0.18.7 : zone d'un poêle multizone — chauffe seulement pendant sa propre demande
      const chauffe = c.hvac_action === "heating" && c.demande !== false;
      return { ...c, type: "chauffage", chauffe, cycle, etat: c.hvac_mode === "off" ? tr("Arrêté") : cycle ? tr("Cycle du poêle") : chauffe ? tr("Chauffe") : tr("Pause") };
    });
    for (const q of d.quotidien || []) {
      if (this._config.exclus.includes(q.entity_id)) continue;
      const etatRelais = this._hass?.states[q.entity_id]?.state;
      liste.push({
        entity_id: q.entity_id, nom: q.nom, type: "relais", quotidien: q, chauffe: etatRelais === "on", cycle: false,
        etat: q.eau_chaude ? tr("Eau chaude") : q.atteint ? tr("Durée du jour atteinte") : q.rattrapage ? tr("Rattrapage en heures creuses") : etatRelais === "on" ? tr("En marche") : tr("Arrêté"),
      });
    }
    return liste;
  }

  /** Sections à afficher, avec leurs éléments (noms personnalisés appliqués). */
  _sections() {
    const elements = this._elements();
    const parEntite = new Map(elements.map((e) => [e.entity_id, e]));
    const places = new Set();
    const sections = this._config.sections.map((s, i) => ({
      ...s, cle: `s${i}`,
      elements: s.chauffages.map((x) => {
        const e = parEntite.get(x.entity);
        if (!e) return null;
        places.add(x.entity);
        return { ...e, nom: x.nom || e.nom };
      }).filter(Boolean),
    }));
    const restants = elements.filter((e) => !places.has(e.entity_id));
    if (!sections.length) return [{ titre: "", moyenne: false, replie: false, cle: "tout", elements }];
    if (this._config.autres && restants.length) sections.push({ titre: tr("Autres"), moyenne: true, replie: false, cle: "autres", elements: restants });
    return sections.filter((s) => s.elements.length);
  }

  /** Moyenne des températures d'une liste d'éléments (chauffages seulement). */
  _moyenne(elements) {
    const t = elements.filter((e) => e.type === "chauffage" && typeof e.temperature === "number").map((e) => e.temperature);
    return t.length ? t.reduce((a, b) => a + b, 0) / t.length : null;
  }

  /** Fenêtre de la frise selon la période choisie. */
  _fenetre() {
    const maintenant = new Date();
    const minuit = new Date(maintenant); minuit.setHours(0, 0, 0, 0);
    const periode = this._config.frise.periode;
    if (periode === "24h") return { debut: new Date(maintenant.getTime() - 86400000), fin: maintenant, periode };
    if (periode === "demain") {
      const demain = new Date(minuit.getTime() + 86400000);
      return { debut: demain, fin: new Date(demain.getTime() + 86400000), periode };
    }
    return { debut: minuit, fin: new Date(minuit.getTime() + 86400000), periode };
  }

  /** Historique de chauffe (hvac_action / état des relais), relu au plus toutes les 5 min. */
  async _lireHistorique() {
    if (!this._hass || !this._donnees) return;
    const { debut, periode } = this._fenetre();
    if (periode === "demain") return;
    const elements = this._elements();
    // 0.18.7 : on lit aussi les capteurs de demande des zones de poêle
    const demandes = Object.fromEntries(elements.filter((e) => e.demande_entite).map((e) => [e.entity_id, e.demande_entite]));
    const entites = [...new Set([...elements.map((e) => e.entity_id), ...Object.values(demandes)])];
    if (!entites.length) return;
    const cle = `${periode}|${entites.join(",")}`;
    if (this._historique?.cle === cle && Date.now() - this._historique.lu < 300000) return;
    if (this._lectureHistorique) return;
    this._lectureHistorique = true;
    try {
      const reponse = await this._hass.callWS({
        type: "history/history_during_period", start_time: debut.toISOString(), end_time: new Date().toISOString(),
        entity_ids: entites, minimal_response: false, no_attributes: false, significant_changes_only: false,
      });
      const periodes = {};
      for (const [entity_id, etats] of Object.entries(reponse || {})) {
        const relais = !entity_id.startsWith("climate.");
        const blocs = [];
        let ouvert = null;
        for (const etat of etats) {
          const instant = (etat.lu ?? etat.lc ?? 0) * 1000;
          const action = relais ? etat.s : etat.a?.hvac_action;
          if (!relais && action === undefined) continue; // attribut absent : état précédent conservé
          const actif = relais ? action === "on" : action === "heating";
          if (actif && ouvert === null) ouvert = Math.max(instant, debut.getTime());
          if (!actif && ouvert !== null) { blocs.push([ouvert, instant]); ouvert = null; }
        }
        if (ouvert !== null) blocs.push([ouvert, Date.now()]);
        periodes[entity_id] = blocs;
      }
      // Zone de poêle : chauffe = poêle en chauffe ∩ demande de la zone
      for (const [entity_id, capteur] of Object.entries(demandes)) {
        periodes[entity_id] = intersection(periodes[entity_id] || [], periodes[capteur] || []);
      }
      this._historique = { cle, lu: Date.now(), periodes };
    } catch (erreur) {
      this._historique = { cle, lu: Date.now(), periodes: {}, erreur: erreur?.message || "Historique indisponible" };
    } finally {
      this._lectureHistorique = false;
    }
    this._afficher();
  }

  // ----- Actions -----------------------------------------------------------------------

  async _appeler(service, donnees = {}) {
    try {
      await this._hass.callService(DOMAINE, service, donnees);
    } catch (erreur) {
      this._erreur = erreur?.message || String(erreur);
      this._afficher();
      return;
    }
    this._planifierLecture();
  }

  async _changerMode(mode) {
    const m = this._donnees?.modes || {};
    if (mode === m.demande && mode !== "invite") return;
    if (mode === "arret" && !confirm(tr("Passer en mode Arrêt ? Tous les chauffages seront arrêtés jusqu'à une sortie manuelle."))) { this._afficher(); return; }
    if (m.demande === "arret" && mode !== "arret" && !confirm(tr("Quitter le mode Arrêt et passer en {mode} ?", { mode: LIBELLES_MODES[mode] }))) { this._afficher(); return; }
    await this._appeler("definir_mode", { mode });
  }

  async _basculerArret() {
    if (this._donnees?.modes?.demande === "arret") {
      if (confirm(tr("Quitter le mode Arrêt ? Le chauffage reprend en Automatique."))) await this._appeler("quitter_arret");
    } else if (confirm(tr("Passer en mode Arrêt ? Tous les chauffages seront arrêtés jusqu'à une sortie manuelle."))) {
      await this._appeler("definir_mode", { mode: "arret" });
    }
  }

  // ----- Rendu ---------------------------------------------------------------------------

  _rendreEntete(d) {
    const e = this._config.entete;
    if (e.style === "aucun") return "";
    const montre = (k) => e.elements.includes(k);
    const m = d.modes || {};
    const elements = this._elements();
    const chauffent = elements.filter((x) => x.type === "chauffage" && x.chauffe).length;
    const total = elements.filter((x) => x.type === "chauffage").length;
    const fonds = {
      present: "linear-gradient(110deg,#14243F 0%,#1D2A44 55%,#3A2418 100%)",
      invite: "linear-gradient(110deg,#1F1A3F 0%,#2C2244 55%,#4A2A24 100%)",
      absent: "linear-gradient(110deg,#151A22 0%,#1A2029 100%)",
      arret: "linear-gradient(110deg,#2A1416 0%,#1A1517 100%)",
    };
    const cleFond = m.invite_fin ? "invite" : m.effectif || "present";
    const degrade = e.style === "degrade";
    const etatTexte = m.demande === "arret" ? tr("Arrêt") : d.vacances ? tr("Vacances") : m.invite_fin ? tr("Invité") : m.present_force ? tr("Présent forcé")
      : chauffent ? tr("Chauffe") : (LIBELLES_EFFECTIFS[m.effectif] || "—");
    const moyenne = d.temperature_moyenne;
    const hauteur = moyenne === null || moyenne === undefined ? 0 : Math.round(Math.max(0, Math.min(1, (moyenne - 10) / 15)) * 44);
    const pastilles = [];
    const tempo = d.tempo || {};
    if (montre("tempo") && tempo.couleur) {
      // 0.20.0 : couleur du lendemain en info-bulle ; pastille orangée si la couleur vient de la mémoire
      const demain = tempo.couleur_demain ? tr("Demain : {couleur}", { couleur: LIBELLES_TEMPO[tempo.couleur_demain] || tempo.couleur_demain }) : "";
      pastilles.push(`<span class="pastille ${tempo.etat === "degrade" ? "alerte" : ""}" title="${echapper(demain)}"><span class="point" style="background:${COULEURS_TEMPO[tempo.couleur] || "#999"}"></span>Tempo ${echapper(LIBELLES_TEMPO[tempo.couleur] || tempo.couleur)}${
        tempo.heures_creuses === null || tempo.heures_creuses === undefined ? "" : tempo.heures_creuses ? " · HC" : " · HP"}</span>`);
    }
    // 0.20.0 : avertissement si Tempo ne répond pas, pour ne pas chercher une panne de l'intégration
    const alerteTempo = tempo.alerte
      ? `<div class="alerte-tempo ${tempo.etat === "panne" ? "panne" : ""}" role="status">⚠ ${echapper(tempo.alerte)}</div>` : "";
    if (montre("saison") && d.saison) pastilles.push(`<span class="pastille">${echapper(LIBELLES_SAISONS[d.saison] || d.saison)}</span>`);
    if (montre("presence") && d.personnes_suivies) {
      // « Présent » = dans le rayon de présence : on précise qui est à la maison et à quelle
      // distance sont les autres (ex. « Eric à la maison · Camille à 28,6 km »).
      const detail = (d.personnes || []).filter((x) => x.present);
      const texte = (x) => (x.distance_km == null || x.distance_km < 0.5 ? tr("{nom} à la maison", { nom: x.nom }) : tr("{nom} à {distance} km", { nom: x.nom, distance: nombre(x.distance_km) }));
      const p = detail.length ? detail.map(texte) : (d.personnes_presentes || []).map((n) => tr("{nom} présent", { nom: n }));
      pastilles.push(`<span class="pastille" title="${echapper(tr("Présent = dans le rayon de présence réglé pour chaque personne"))}">${p.length ? echapper(p.join(" · ")) : tr("Personne dans le rayon de présence")}</span>`);
    }
    if (montre("solaire") && d.solaire && d.solaire.surplus_w !== null && d.solaire.surplus_w !== undefined) {
      pastilles.push(`<span class="pastille solaire">${tr("Solaire +{puissance} W", { puissance: nombre(d.solaire.surplus_w, 0) })}</span>`);
    }
    if (montre("cumulus")) {
      for (const q of d.quotidien || []) pastilles.push(`<span class="pastille">${echapper(q.nom)} ${nombre(q.heures)} h / ${nombre(q.duree_h)} h</span>`);
    }
    if (montre("gain") && d.gains_solaires?.solaire_kwh > 0) {
      // 0.19.0 : le montant n'est donné qu'aux profils qui voient les coûts
      const euros = d.gains_solaires.solaire_eur != null
        ? ` · ${Number(d.gains_solaires.solaire_eur).toLocaleString(LOCALE(), { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €` : "";
      pastilles.push(`<span class="pastille solaire">${tr("Solaire aujourd'hui {energie} kWh", { energie: nombre(d.gains_solaires.solaire_kwh) })}${euros}</span>`);
    }
    if (montre("stock")) {
      for (const st of d.stocks || []) {
        const qte = st.conditionnement ? `${nombre(st.restant_cond, 0)} ${st.conditionnement}s` : `${nombre(st.restant, 0)} ${st.unite}`;
        pastilles.push(`<span class="pastille ${st.alerte ? "alerte" : ""}">${echapper(st.nom)} ${echapper(qte)}${st.autonomie_jours != null ? ` · ${tr("{jours} j", { jours: st.autonomie_jours })}` : ""}</span>`);
      }
    }
    if (d.vacances) {
      pastilles.push(`<span class="pastille invite">${echapper(tr("Vacances « {nom} » · retour le {date}", { nom: d.vacances.nom, date: new Date(d.vacances.fin).toLocaleDateString(LOCALE(), { day: "numeric", month: "short" }) }))}</span>`);
    }
    if (m.invite_fin) pastilles.push(`<span class="pastille invite">${tr("Invité : encore {duree}", { duree: restant(m.invite_fin) })}</span>`);
    const options = Object.entries(LIBELLES_MODES)
      .map(([cle, libelle]) => `<button type="button" class="mode ${cle === m.demande ? "actif" : ""}" data-mode="${cle}" aria-pressed="${cle === m.demande}">${libelle}</button>`).join("");
    return `<section class="entete ${degrade ? "degrade" : "sobre"}" style="${degrade ? `background:${fonds[cleFond] || fonds.present}` : ""}">
      <div class="entete-haut">
        <div class="icone-flamme ${chauffent ? "chaud" : ""}" aria-hidden="true">
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3c1 3 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3.5 2-4.5 0 2 1 3 2 3 0-3-1-5 1-8.5z"/></svg>
        </div>
        <div class="entete-texte">
          <div class="ligne-titre">
            ${this._config.titre !== "" ? `<h1>${echapper(this._config.titre ?? tr("Chauffage"))}</h1>` : ""}
            <span class="pastille etat"><span class="point" style="background:${chauffent ? "#FF8A3D" : "#7D8695"}"></span>${echapper(etatTexte)}</span>
          </div>
          ${montre("resume") ? `<p class="resume">${chauffent > 1 ? tr("{n} chauffages sur {total} chauffent", { n: chauffent, total }) : tr("{n} chauffage sur {total} chauffe", { n: chauffent, total })}</p>` : ""}
          ${alerteTempo}
          ${pastilles.length ? `<div class="pastilles">${pastilles.join("")}</div>` : ""}
        </div>
        ${montre("moyenne") || montre("exterieur") ? `<div class="thermo">
          ${montre("moyenne") ? `<svg width="22" height="64" viewBox="0 0 22 64" aria-hidden="true">
            <rect x="7" y="2" width="8" height="46" rx="4" fill="none" stroke="currentColor" stroke-opacity=".5" stroke-width="1.5"/>
            <rect x="9.5" y="${46 - hauteur}" width="3" height="${hauteur}" rx="1.5" fill="#FF8A3D"/>
            <circle cx="11" cy="54" r="7" fill="#FF8A3D"/></svg>` : ""}
          <div>
            ${montre("moyenne") ? `<div class="grande-temp">${degres(moyenne)}</div>` : ""}
            <div class="petit">${montre("moyenne") ? tr("moyenne") : ""}${montre("moyenne") && montre("exterieur") ? " · " : ""}${montre("exterieur") ? tr("ext. {temperature}", { temperature: degres(d.temperature_exterieure) }) : ""}</div>
          </div>
        </div>` : ""}
      </div>
      ${(montre("mode") || montre("arret")) && this._droits.modes ? `<div class="entete-bas">
        ${montre("mode") ? `<div class="modes" role="group" aria-label="${tr("Mode de la maison")}">${options}</div>` : ""}
        <span class="ressort"></span>
        ${montre("arret") ? `<button type="button" id="arret" class="${m.demande === "arret" ? "sortie" : "arret"}">${m.demande === "arret" ? tr("Sortir du mode Arrêt") : tr("Arrêt")}</button>` : ""}
      </div>` : ""}
    </section>`;
  }

  _rendreTuile(e) {
    const t = this._config.tuile;
    const flamme = e.chauffe || e.cycle;
    const icone = flamme
      ? `<svg class="${t.flamme && e.chauffe ? "flamme" : ""}" width="20" height="20" viewBox="0 0 24 24" fill="${e.cycle ? "#F5C46B" : "#FF8A3D"}" aria-hidden="true"><path d="M12 2c1.2 3.4 6 5.6 6 11a6 6 0 0 1-12 0c0-2.4 1.2-4.2 2.4-5.4 0 2.4 1.2 3.6 2.4 3.6 0-3.6-1.2-6 1.2-9.2z"/></svg>`
      : e.type === "relais"
        ? `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M7 3h10v18H7z"/><path d="M10 7h4M12 11v6"/></svg>`
        : `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="4" y="5" width="16" height="14" rx="3"/><path d="M8 9v6M12 9v6M16 9v6"/></svg>`;
    let grand; let consigne; let sous = ""; let jauge;
    if (e.type === "relais") {
      const q = e.quotidien;
      grand = `${nombre(q.heures)} h`;
      consigne = tr("sur {duree} h", { duree: nombre(q.duree_h) });
      jauge = Math.min(1, q.duree_h ? q.heures / q.duree_h : 0);
    } else {
      grand = degres(e.temperature);
      consigne = e.hvac_mode === "off" ? tr("arrêté") : e.consigne !== null && e.consigne <= 8 ? tr("hors-gel") : `→ ${degres(e.consigne)}`;
      // Prochaine plage : consigne, ou « arrêt » pour une plage d'arrêt (0.16.7)
      sous = t.prochaine && e.prochaine ? tr("{consigne} à {heure}", { consigne: e.prochaine.consigne === null ? tr("arrêt") : degres(e.prochaine.consigne), heure: heure(e.prochaine.heure) }) : "";
      jauge = typeof e.temperature === "number" ? Math.max(0, Math.min(1, (e.temperature - 15) / 8)) : 0;
    }
    return `<article class="tuile ${flamme ? "chaude" : ""}" data-entite="${echapper(e.entity_id)}" tabindex="0">
      <div class="tuile-haut">
        <div class="tuile-icone">${icone}</div>
        <div class="tuile-nom"><h3>${echapper(e.nom)}</h3><p>${echapper(e.etat)}${t.raison && e.raison ? ` · ${echapper(e.raison)}` : ""}</p></div>
      </div>
      <div class="tuile-bas">
        <div class="grande-temp">${grand}</div>
        ${t.consigne ? `<div class="droite"><div class="consigne">${echapper(consigne)}</div>${sous ? `<div class="petit">${echapper(sous)}</div>` : ""}</div>` : ""}
      </div>
      ${t.jauge ? `<div class="jauge" aria-hidden="true"><div style="width:${Math.round(jauge * 100)}%;background:${flamme ? "#FF8A3D" : "#5B6577"}"></div></div>` : ""}
    </article>`;
  }

  _ouverte(s) {
    return this._ouvertes[s.cle] ?? !s.replie;
  }

  _rendreSectionTitre(s) {
    if (!s.titre) return "";
    const moy = this._moyenne(s.elements);
    const chauffent = s.elements.filter((e) => e.chauffe).length;
    const ouverte = this._ouverte(s);
    return `<button type="button" class="section-titre" data-section="${s.cle}" data-replie="${s.replie}" aria-expanded="${ouverte}">
      <span class="chevron" aria-hidden="true">${ouverte ? "▾" : "▸"}</span>
      <h2>${echapper(s.titre)}</h2>
      <span class="petit">${chauffent ? (chauffent > 1 ? tr("{n} chauffent sur {total}", { n: chauffent, total: s.elements.length }) : tr("{n} chauffe sur {total}", { n: chauffent, total: s.elements.length })) : tr("rien ne chauffe")}</span>
      <span class="ressort"></span>
      ${s.moyenne && moy !== null ? `<span class="moy">${degres(moy)}</span><span class="petit">${tr("moyenne")}</span>` : ""}
    </button>`;
  }

  _rendreSections(sections) {
    return sections.map((s) => `<section class="section">${this._rendreSectionTitre(s)}
      ${this._ouverte(s) || !s.titre ? `<div class="tuiles">${s.elements.map((e) => this._rendreTuile(e)).join("")}</div>` : ""}</section>`).join("");
  }

  _rendreListe(sections) {
    return sections.map((s) => {
      const lignes = s.elements.map((e) => {
        const valeur = e.type === "relais" ? `${nombre(e.quotidien.heures)} h / ${nombre(e.quotidien.duree_h)} h`
          : `${degres(e.temperature)} <span class="petit">${e.consigne !== null && e.consigne <= 8 ? tr("hors-gel") : `→ ${degres(e.consigne)}`}</span>`;
        return `<div class="ligne-liste" data-entite="${echapper(e.entity_id)}" tabindex="0">
          <span class="point" style="background:${e.cycle ? "#F5C46B" : e.chauffe ? "#FF8A3D" : "#5B6577"}"></span>
          <span class="nom">${echapper(e.nom)}</span><span class="petit etat">${echapper(e.etat)}</span>
          <span class="ressort"></span><span class="valeur">${valeur}</span></div>`;
      }).join("");
      return `<section class="section">${this._rendreSectionTitre(s)}${this._ouverte(s) || !s.titre ? `<div class="liste">${lignes}</div>` : ""}</section>`;
    }).join("");
  }

  _rendreFrise(sections) {
    const { debut, fin, periode } = this._fenetre();
    const t0 = debut.getTime(); const t1 = fin.getTime();
    const largeur = t1 - t0;
    const pct = (t) => `${(Math.max(0, Math.min(1, (t - t0) / largeur)) * 100).toFixed(2)}%`;
    const pctLargeur = (a, b) => `${(Math.max(0, (Math.min(b, t1) - Math.max(a, t0)) / largeur) * 100).toFixed(2)}%`;
    const graduations = [0, 4, 8, 12, 16, 20, 24].map((h) => {
      const t = new Date(t0 + h * 3600000);
      return `<span style="left:${(h / 24 * 100).toFixed(2)}%;transform:translateX(${h === 0 ? "0" : h === 24 ? "-100%" : "-50%"})">${t.getHours()}h</span>`;
    }).join("");
    const minuit = new Date(); minuit.setHours(0, 0, 0, 0);
    const plagesAbsolues = (e) => {
      const blocs = [];
      const ajouter = (plages, jour0) => {
        if (!plages) { blocs.push([jour0, jour0 + 86400000, null]); return; }
        plages.forEach(([d, t], i) => {
          const f = i + 1 < plages.length ? plages[i + 1][0] : 1440;
          blocs.push([jour0 + d * 60000, jour0 + f * 60000, t]);
        });
      };
      const p = e.plages || {};
      ajouter(p.aujourdhui, minuit.getTime());
      ajouter(p.demain, minuit.getTime() + 86400000);
      return blocs.filter(([a, b]) => b > t0 && a < t1);
    };
    const maintenant = Date.now();
    const historique = this._historique?.periodes || {};
    const lignes = (s) => s.elements.map((e) => {
      const fond = e.type === "chauffage" ? plagesAbsolues(e).map(([a, b, t]) => {
        const couleur = teinte(t);
        const texte = (Math.min(b, t1) - Math.max(a, t0)) / largeur > 0.1 && couleur ? degres(t) : "";
        return `<div class="plage ${couleur ? "" : "horsgel"}" style="left:${pct(a)};width:${pctLargeur(a, b)};${couleur ? `background:${couleur}` : ""}" title="${t === null ? tr("arrêt") : degres(t)}">${texte}</div>`;
      }).join("") : "";
      const blocs = periode === "demain" ? [] : (historique[e.entity_id] || []);
      const total = blocs.reduce((somme, [a, b]) => somme + Math.max(0, Math.min(b, t1) - Math.max(a, t0)), 0) / 1000;
      const chauffes = blocs.map(([a, b]) => `<div class="chauffe" style="left:${pct(a)};width:${pctLargeur(a, b)}" title="${heure(new Date(a).toISOString())} – ${heure(new Date(b).toISOString())}"></div>`).join("");
      const trait = maintenant > t0 && maintenant < t1 ? `<div class="maintenant" style="left:${pct(maintenant)}"></div>` : "";
      const detail = e.type === "relais" ? `${nombre(e.quotidien.heures)} h / ${nombre(e.quotidien.duree_h)} h`
        : `${degres(e.temperature)}${e.consigne !== null && e.consigne !== undefined ? ` → ${e.consigne <= 8 ? tr("hors-gel") : degres(e.consigne)}` : ""}`;
      return `<div class="frise-ligne" data-entite="${echapper(e.entity_id)}" tabindex="0">
        <div class="frise-nom"><span class="point" style="background:${e.cycle ? "#F5C46B" : e.chauffe ? "#FF8A3D" : "#5B6577"}"></span>
          <div><div class="nom">${echapper(e.nom)}</div><div class="petit">${detail}</div></div></div>
        <div class="piste">${fond}${chauffes}${trait}</div>
        <div class="total">${periode === "demain" ? "" : duree(total)}</div>
      </div>`;
    }).join("");
    const choix = PERIODES.map(([k, l]) => `<button type="button" class="mode ${k === periode ? "actif" : ""}" data-periode="${k}" aria-pressed="${k === periode}">${l}</button>`).join("");
    return `<section class="frise">
      <div class="frise-outils"><div class="modes" role="group" aria-label="${tr("Période")}">${choix}</div>
        ${this._historique?.erreur ? `<span class="petit">${tr("Historique indisponible : {erreur}", { erreur: echapper(this._historique.erreur) })}</span>` : ""}</div>
      <div class="defile"><div class="frise-grille">
        <div class="frise-ligne entete-frise"><span class="petit">${tr("Chauffage")}</span><div class="graduations">${graduations}</div><span class="petit total">${tr("Chauffe")}</span></div>
        ${sections.map((s) => {
          const moy = this._moyenne(s.elements);
          return `${s.titre ? `<div class="frise-section"><h2>${echapper(s.titre)}</h2>${s.moyenne && moy !== null ? `<span class="petit">${tr("moyenne {temperature}", { temperature: degres(moy) })}</span>` : ""}</div>` : ""}${lignes(s)}`;
        }).join("")}
      </div></div>
      <div class="legende">
        <span><i style="background:#E8553A"></i>${tr("Chauffe réelle")}</span>
        <span><i style="background:#2E3D5E"></i>${tr("Consigne prévue (teinte = température)")}</span>
        <span><i class="horsgel"></i>${tr("Hors-gel / pas de planning")}</span>
        <span><i style="width:2px;background:var(--primary-text-color,#fff)"></i>${tr("Maintenant")}</span>
      </div>
    </section>`;
  }

  /** Paramètres du lien vers le panneau pour un contact (ou l'aiguillage) d'un chauffage. */
  _lienContact(e, etape) {
    const ch = { onglet: "chauffages", chauffage: e.entity_id };
    const jour = (new Date().getDay() + 6) % 7;  // lundi = 0, comme le panneau
    const liens = {
      mode: { onglet: "presence" }, invite: { onglet: "presence" }, absent: { onglet: "presence" },
      fenetre: { onglet: "ouvertures" },
      service: { ...ch, rubrique: "service" }, tempo: { ...ch, rubrique: "tempo" }, exterieur: { ...ch, rubrique: "exterieur" },
      planning: e.modele_id ? { onglet: "modeles", modele: e.modele_id } : ch,
      saison: e.modele_id ? { onglet: "modeles", modele: e.modele_id } : ch,
      plage: e.planning_id ? { onglet: "plannings", planning: e.planning_id, jour } : ch,
      consigne: e.planning_id ? { onglet: "plannings", planning: e.planning_id, jour } : ch,
      manuel: { onglet: "journal" },
    };
    return liens[etape] || ch;
  }

  /** Ouvre le panneau de l'intégration à l'endroit demandé (navigation Home Assistant). */
  _ouvrirPanneau(params) {
    history.pushState(null, "", `${CHEMIN_PANNEAU}?${new URLSearchParams(params)}`);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  /**
   * Géométrie de l'armoire (0.18.5) : largeur du dessin = largeur réelle de la carte, pour que
   * le texte garde sa taille (un dessin de 680 de large agrandi à toute la carte grossissait
   * les polices). Les abscisses sont réparties proportionnellement à la largeur.
   */
  _geometrie() {
    const largeur = Math.round((this.getBoundingClientRect?.().width || 0) - 32);
    const W = largeur > 0 ? Math.max(480, Math.min(1800, largeur)) : 680;
    const k = W / 680;
    const AX = CONTACTS.map((_, i) => Math.round((150 + i * 44) * k));
    const aig = Math.round(518 * k);
    return { W, AX, aig, aigG: aig - 32, aigD: aig + 32, voyant: aig + 32 + 26, cadran: W - 52 };
  }

  /** Une ligne de l'armoire : rail, contacts, aiguillage, voyant et cadran. */
  _ligneAutomate(e, y, admin, g) {
    const { AX } = g;
    const coupe = CONTACTS.findIndex(([k]) => k === e.etape);
    const stop = coupe < 0 ? CONTACTS.length : coupe;  // index du premier contact ouvert
    const traits = [];
    const fil = (x1, x2, on) => traits.push(`<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" stroke="${on ? "#F2B33D" : "#5A5F57"}" stroke-width="2.5" ${on ? `stroke-dasharray="6 6" class="courant"` : ""}/>`);
    const bornes = [28, ...AX.flatMap((x) => [x - 11, x + 11]), g.aigG];
    for (let i = 0; i < bornes.length; i += 2) fil(bornes[i], bornes[i + 1], i / 2 <= stop);
    const contacts = CONTACTS.map(([k, libelle], i) => {
      const x = AX[i];
      const ouvert = i === stop, evalue = i <= stop;
      const titre = ouvert ? tr("{contact} : ouvert — {raison}", { contact: libelle, raison: e.raison || "" }) : evalue ? tr("{contact} : passant", { contact: libelle }) : tr("{contact} : non évalué (la ligne est coupée avant)", { contact: libelle });
      const lien = admin ? ` class="contact" data-lien='${echapper(JSON.stringify(this._lienContact(e, k)))}' tabindex="0" role="link"` : "";
      return `<g${lien} opacity="${evalue ? 1 : 0.45}"><title>${echapper(titre)}${admin ? ` — ${tr("cliquer pour ouvrir le réglage")}` : ""}</title>
        <rect x="${x - 18}" y="${y - 20}" width="36" height="32" fill="transparent"/>
        <circle cx="${x - 11}" cy="${y}" r="3.5" fill="${evalue ? "#F2B33D" : "#8A8F86"}"/>
        <circle cx="${x + 11}" cy="${y}" r="3.5" fill="${i < stop ? "#F2B33D" : "#8A8F86"}"/>
        <line x1="${x - 11}" y1="${y}" x2="${ouvert ? x + 5 : x + 11}" y2="${ouvert ? y - 15 : y}" stroke="${ouvert ? "#D9483B" : "#D8C08A"}" stroke-width="3" stroke-linecap="round"/></g>`;
    }).join("");
    const alim = stop === CONTACTS.length;
    const aig = alim ? (AIGUILLAGE[e.etape] || tr("Planning")) : "—";
    const sortie = alim && e.hvac_mode !== "off";
    const lienAig = admin && alim ? ` class="contact" data-lien='${echapper(JSON.stringify(this._lienContact(e, e.etape || "consigne")))}' tabindex="0" role="link"` : "";
    const angle = typeof e.consigne === "number" && e.hvac_mode !== "off" ? Math.max(-120, Math.min(120, (e.consigne - 17.5) * 9.6)) : -120;
    const a = (angle * Math.PI) / 180;
    return `${traits.join("")}${contacts}
      <g class="contact-nom" data-selection="${echapper(e.entity_id)}" tabindex="0"><title>${echapper(tr("{nom} : machine à billes", { nom: e.nom }))}</title>
        <text x="36" y="${y - 17}" class="auto-nom">${echapper(e.nom)}</text></g>
      <g${lienAig}><title>${echapper(tr("Aiguillage : {etape}", { etape: aig }))}</title>
        <rect x="${g.aigG}" y="${y - 12}" width="64" height="24" rx="5" fill="#3A3328" stroke="${alim ? "#F2B33D" : "#5A5F57"}"/>
        <text x="${g.aig}" y="${y}" class="auto-aig" fill="${alim ? "#F2D58A" : "#8A8F86"}">${aig}</text></g>
      <line x1="${g.aigD}" y1="${y}" x2="${g.cadran - 18}" y2="${y}" stroke="${sortie ? "#F2B33D" : "#5A5F57"}" stroke-width="2.5" ${sortie ? `stroke-dasharray="6 6" class="courant"` : ""}/>
      <circle cx="${g.voyant}" cy="${y - 14}" r="5" fill="${VOYANTS[e.etape] || "#8A8F86"}" stroke="#1A1C19"><title>${echapper(e.raison || "")}</title></circle>
      <g data-entite="${echapper(e.entity_id)}" tabindex="0" style="cursor:pointer"><title>${echapper(e.nom)} : ${e.hvac_mode === "off" ? tr("arrêté") : degres(e.consigne)}</title>
        <circle cx="${g.cadran}" cy="${y}" r="18" fill="#EFE3C4" stroke="#B08D57" stroke-width="2"/>
        <line x1="${g.cadran}" y1="${y}" x2="${(g.cadran + 13 * Math.sin(a)).toFixed(1)}" y2="${(y - 13 * Math.cos(a)).toFixed(1)}" stroke="#7A2A1E" stroke-width="2.5" stroke-linecap="round"/>
        <text x="${g.cadran}" y="${y + 33}" class="auto-temp">${typeof e.temperature === "number" ? `<tspan>${degres(e.temperature)}</tspan>` : ""}<tspan class="auto-cons">${e.hvac_mode === "off" ? (typeof e.temperature === "number" ? ` · ${tr("arrêt")}` : tr("arrêt")) : typeof e.consigne === "number" ? `${typeof e.temperature === "number" ? " → " : ""}${e.consigne <= 8 ? tr("hors-gel") : degres(e.consigne)}` : ""}</tspan></text></g>
      <text x="${AX[0]}" y="${y + 19}" class="auto-raison">${echapper((e.raison || "").slice(0, Math.round(70 * g.W / 680)))}</text>`;
  }

  /** Vue « automate » : armoire à relais par section, puis la machine à billes du chauffage choisi. */
  _rendreAutomate(sections) {
    const admin = !!this._droits.panneau; // 0.19.0 : liens vers le panneau selon le profil
    const groupes = sections.map((s) => ({ ...s, elements: s.elements.filter((e) => e.type === "chauffage") }))
      .filter((s) => s.elements.length);
    const hs = (this._donnees.chauffages_hors_service || []).filter((c) => !this._config.exclus.includes(c.entity_id))
      .map((c) => ({ ...c, type: "chauffage" }));
    if (hs.length) groupes.push({ titre: tr("Hors service"), cle: "hs", replie: false, elements: hs });
    const tous = groupes.flatMap((g) => g.elements);
    if (!tous.length) return "";
    if (!tous.some((e) => e.entity_id === this._autoSel)) this._autoSel = tous[0].entity_id;
    const g = this._geometrie();
    this._geo = g;
    const { W, AX } = g;
    const entete = `<svg viewBox="0 0 ${W} 22" width="100%" aria-hidden="true">
      <text x="24" y="14" class="auto-col">${tr("Rail")}</text>${CONTACTS.map(([, l], i) => `<text x="${AX[i]}" y="14" class="auto-col">${l}</text>`).join("")}
      <text x="${g.aig}" y="14" class="auto-col">${tr("Aiguillage")}</text><text x="${g.cadran}" y="14" class="auto-col">${tr("Cadran")}</text></svg>`;
    const armoires = groupes.map((gr) => {
      const h = 18 + gr.elements.length * 62;
      const lignes = gr.elements.map((e, k) => this._ligneAutomate(e, 40 + k * 62, admin, g)).join("");
      const titre = gr.titre ? `<div class="auto-titre">${echapper(gr.titre)}</div>` : "";
      return `${titre}<svg class="armoire" viewBox="0 0 ${W} ${h}" width="100%" role="img" aria-label="${echapper(tr("Armoire à relais {titre}", { titre: gr.titre || "" }))}">
        <rect x="2" y="2" width="${W - 4}" height="${h - 4}" rx="10" fill="#262A25" stroke="#B08D57" stroke-width="2"/>
        <rect x="20" y="10" width="8" height="${h - 20}" rx="3" fill="#C27A48"/>${lignes}</svg>`;
    }).join("");
    const choisi = tous.find((e) => e.entity_id === this._autoSel);
    const coupe = CONTACTS.findIndex(([k]) => k === choisi.etape);
    const machine = `<svg class="armoire" viewBox="0 0 ${W} 130" width="100%" role="img" aria-label="${echapper(tr("Machine à billes : {nom}", { nom: choisi.nom }))}">
      <rect x="2" y="2" width="${W - 4}" height="126" rx="10" fill="#262A25" stroke="#B08D57" stroke-width="2"/>
      <text x="20" y="20" class="auto-col auto-gauche">${tr("Machine à billes")}</text>
      <text x="${W - 20}" y="20" class="auto-nom" text-anchor="end">${echapper(choisi.nom)}</text>
      <line x1="20" y1="48" x2="${g.aigD}" y2="48" stroke="#B08D57" stroke-width="3"/>
      ${AX.map((x, i) => `<line x1="${x + 18}" y1="32" x2="${x + 18}" y2="${i === coupe ? 58 : 46}" stroke="${i === coupe ? "#D9483B" : "#D8C08A"}" stroke-width="3" stroke-linecap="round"/>
        <rect x="${x - 16}" y="70" width="32" height="34" rx="4" fill="#1C1F1B" stroke="#5A5F57"/><text x="${x}" y="116" class="auto-col">${CONTACTS[i][1]}</text>`).join("")}
      ${(() => { // 0.19.2 : bac final calé après le dernier contact (il chevauchait le bac « Plage »)
        const x = AX[AX.length - 1] + 26, l = Math.max(64, g.aigD + 24 - x);
        return `<rect x="${x}" y="70" width="${l}" height="34" rx="4" fill="#1C1F1B" stroke="#5A5F57"/><text x="${x + l / 2}" y="116" class="auto-col">${echapper(AIGUILLAGE[choisi.etape] || tr("Consigne"))}</text>`;
      })()}
      <circle id="bille" cx="20" cy="41" r="7" fill="#E0B341" stroke="#7A5A1E" stroke-width="1.5" data-arret="${coupe < 0 ? Math.round(AX[AX.length - 1] + 26 + Math.max(64, g.aigD + 24 - AX[AX.length - 1] - 26) / 2) : AX[coupe]}"/></svg>`;
    return `<div class="automate">${entete}${armoires}${machine}
      <div class="legende"><span><i style="background:#D9483B"></i>${tr("Arrêt imposé")}</span><span><i style="background:#E8833A"></i>${tr("Arrêt levable à la main")}</span>
      <span><i style="background:#F2B33D"></i>${tr("Manuel")}</span><span><i style="background:#6FA8DC"></i>${tr("Invité / Absent")}</span><span><i style="background:#6FCF7A"></i>${tr("Planning")}</span></div>
      ${admin ? `<div class="petit">${tr("Cliquez sur un contact pour ouvrir son réglage, sur un nom pour sa machine à billes, sur un cadran pour le thermostat.")}</div>` : ""}</div>`;
  }

  /** Fait rouler la bille jusqu'au contact qui coupe la ligne, puis la fait tomber dans son bac. */
  _lancerBille() {
    const bille = this.shadowRoot.getElementById("bille");
    if (!bille) return;
    const arret = Number(bille.dataset.arret);
    const reduit = document.documentElement.hasAttribute("data-reduce-motion") || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduit) { bille.setAttribute("cx", arret); bille.setAttribute("cy", 87); return; }
    const etapes = [...(this._geo?.AX || []).filter((x) => x < arret), arret];
    etapes.forEach((x, i) => setTimeout(() => bille.setAttribute("cx", x), 150 + i * 320));
    setTimeout(() => bille.setAttribute("cy", 87), 150 + etapes.length * 320);
  }

  _afficher() {
    const d = this._donnees;
    let contenu;
    if (!d) {
      contenu = `<div class="info">${echapper(this._erreur || tr("Chargement…"))}</div>`;
    } else {
      const sections = this._sections();
      const corps = this._config.vue === "automate" ? this._rendreAutomate(sections)
        : this._config.vue === "couts" ? (this._droits.couts ? this._rendreCouts()
          : `<div class="info">${tr("Votre profil ne permet pas de voir les coûts du chauffage.")}</div>`)
        : this._config.vue === "frise" ? this._rendreFrise(sections)
        : this._config.vue === "liste" ? this._rendreListe(sections) : this._rendreSections(sections);
      // 0.25.0 : version en cache → avis et bouton, jamais de rechargement d'office
      const perime = d.version && d.version !== VERSION_CARTE
        ? `<div class="avis-version"><span>${tr("Nouvelle version {version} installée.", { version: echapper(d.version) })}</span><button id="recharger">${tr("Recharger")}</button></div>` : "";
      contenu = `${perime}${this._rendreEntete(d)}${corps || `<div class="info">${tr("Aucun chauffage à afficher.")}</div>`}
        ${this._erreur ? `<div class="erreur">${echapper(this._erreur)}</div>` : ""}`;
    }
    this.shadowRoot.innerHTML = `<style>${STYLE_CARTE}</style><ha-card><div class="carte">${contenu}</div></ha-card>`;
    const racine = this.shadowRoot;
    racine.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => this._changerMode(b.dataset.mode)));
    racine.getElementById("arret")?.addEventListener("click", () => this._basculerArret());
    racine.getElementById("recharger")?.addEventListener("click", () => rechargerPage());
    racine.querySelectorAll("[data-periode]").forEach((b) => b.addEventListener("click", () => {
      this._config.frise.periode = b.dataset.periode;
      this._lireHistorique();
      this._afficher();
    }));
    racine.querySelectorAll("[data-periode-couts]").forEach((b) => b.addEventListener("click", () => {
      this._config.couts.periode = b.dataset.periodeCouts;
      this._lireCouts(true);
      this._afficher();
    }));
    racine.querySelectorAll("[data-section]").forEach((b) => b.addEventListener("click", () => {
      const cle = b.dataset.section;
      this._ouvertes[cle] = !(this._ouvertes[cle] ?? b.dataset.replie !== "true");
      this._afficher();
    }));
    // Vue automate : contacts = liens vers le panneau, noms = choix de la machine à billes.
    racine.querySelectorAll("[data-lien]").forEach((el) => {
      const ouvrir = () => this._ouvrirPanneau(JSON.parse(el.dataset.lien));
      el.addEventListener("click", ouvrir);
      el.addEventListener("keydown", (ev) => { if (ev.key === "Enter") ouvrir(); });
    });
    racine.querySelectorAll("[data-selection]").forEach((el) => {
      const choisir = () => { this._autoSel = el.dataset.selection; this._afficher(); };
      el.addEventListener("click", choisir);
      el.addEventListener("keydown", (ev) => { if (ev.key === "Enter") choisir(); });
    });
    if (this._config.vue === "automate") this._lancerBille();
    // Clic (ou Entrée) sur un chauffage : fiche Home Assistant de l'entité.
    racine.querySelectorAll("[data-entite]").forEach((el) => {
      const ouvrir = () => this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: el.dataset.entite } }));
      el.addEventListener("click", ouvrir);
      el.addEventListener("keydown", (ev) => { if (ev.key === "Enter") ouvrir(); });
    });
  }
}

const STYLE_CARTE = `
.avis-version { display:flex; align-items:center; justify-content:space-between; gap:8px; margin:0 0 10px; padding:8px 10px; border-radius:10px; background:rgba(255,152,0,.15); font-size:13px; }
.avis-version button { font:inherit; padding:4px 12px; border-radius:8px; border:1px solid currentColor; background:transparent; color:inherit; cursor:pointer; }
:host { display:block; }
.automate { display:flex; flex-direction:column; gap:6px; }
.automate svg text { font-family:inherit; }
.auto-col { font-size:12px; fill:#C9A46A; text-anchor:middle; } .auto-col.auto-gauche { text-anchor:start; }
.auto-nom { font-size:14px; font-weight:500; fill:#E8DCC0; cursor:pointer; }
.auto-aig { font-size:12px; text-anchor:middle; dominant-baseline:central; }
.auto-raison { font-size:12px; fill:#BFB49A; }
  .auto-temp { font-size:12px; fill:#E8DCC0; text-anchor:middle; }
  .auto-cons { fill:#F2D58A; }
.auto-titre { font-size:13px; font-weight:500; color:var(--secondary-text-color); margin-top:4px; }
.contact { cursor:pointer; }
.contact:hover rect, .contact:focus rect { fill:rgba(242,230,200,.12); }
#bille { transition:cx .3s linear, cy .35s ease-in; }
@media (prefers-reduced-motion: no-preference) { .courant { animation:flux .7s linear infinite; } }
@keyframes flux { to { stroke-dashoffset:-12; } }
.carte { padding:12px; display:flex; flex-direction:column; gap:16px; color:var(--primary-text-color); }
.petit { font-size:12px; color:var(--secondary-text-color); }
.point { width:9px; height:9px; border-radius:50%; flex:none; display:inline-block; }
.ressort { flex:1 1 auto; }
.pastille { display:inline-flex; align-items:center; gap:6px; font-size:12px; font-weight:500; padding:5px 10px; border-radius:999px; background:rgba(127,127,127,.16); white-space:nowrap; }
.alerte-tempo { margin:8px 0 4px; padding:8px 12px; border-radius:10px; font-size:12px; line-height:1.4; background:rgba(232,131,58,.16); color:#F5B27A; border:1px solid rgba(232,131,58,.35); }
.alerte-tempo.panne { background:rgba(255,95,95,.14); color:#FF9F9F; border-color:rgba(255,95,95,.35); }
.pastille.solaire { color:#F5C46B; } .pastille.alerte { color:#FF8F8F; } .pastille.invite { color:var(--primary-color); }
.entete { border-radius:18px; overflow:hidden; border:1px solid rgba(127,127,127,.25); }
.entete.degrade { color:#E8EAED; } .entete.degrade .petit, .entete.degrade .resume { color:#C9D1DC; }
.entete.degrade .pastille { background:rgba(255,255,255,.1); }
.entete.sobre { background:var(--secondary-background-color, rgba(127,127,127,.08)); }
.entete-haut { display:flex; align-items:center; gap:16px; padding:18px 20px; flex-wrap:wrap; }
.icone-flamme { width:52px; height:52px; border-radius:50%; display:flex; align-items:center; justify-content:center; flex:none; background:rgba(127,127,127,.2); color:#9AA4B2; }
.icone-flamme.chaud { background:rgba(255,138,61,.18); color:#FF8A3D; }
.entete-texte { flex:1 1 240px; min-width:0; }
.ligne-titre { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
h1 { margin:0; font-size:21px; font-weight:600; }
.resume { margin:4px 0 0; font-size:13px; }
.pastilles { display:flex; gap:6px; flex-wrap:wrap; margin-top:10px; }
.thermo { display:flex; align-items:center; gap:10px; color:inherit; }
.grande-temp { font-size:28px; font-weight:700; letter-spacing:-.02em; }
.thermo .grande-temp { color:#FF9A55; }
.entete-bas { display:flex; align-items:center; gap:10px; padding:10px 20px; background:rgba(0,0,0,.18); flex-wrap:wrap; }
.entete.sobre .entete-bas { background:transparent; border-top:1px solid rgba(127,127,127,.2); }
.modes { display:flex; gap:4px; background:rgba(0,0,0,.2); padding:4px; border-radius:999px; flex-wrap:wrap; }
.entete.sobre .modes, .frise .modes { background:rgba(127,127,127,.14); }
button.mode { min-height:34px; padding:0 13px; border:0; border-radius:999px; font:inherit; font-size:13px; font-weight:600; cursor:pointer; background:transparent; color:inherit; }
button.mode.actif { background:#FF8A3D; color:#1A0F06; }
#arret { min-height:40px; padding:0 16px; border-radius:999px; font:inherit; font-size:14px; font-weight:600; cursor:pointer; }
#arret.arret { border:1px solid #9B3B3B; background:transparent; color:#FF9B9B; }
#arret.sortie { border:0; background:var(--primary-color); color:#fff; }
.section { display:flex; flex-direction:column; gap:10px; }
.section-titre { all:unset; display:flex; align-items:baseline; gap:10px; cursor:pointer; padding:2px 4px; flex-wrap:wrap; }
.section-titre:focus-visible { outline:2px solid var(--primary-color); border-radius:6px; }
.section-titre h2 { margin:0; font-size:16px; font-weight:600; }
.section-titre .moy { font-size:19px; font-weight:700; color:#FF9A55; }
.chevron { color:var(--secondary-text-color); width:12px; }
.tuiles { display:grid; grid-template-columns:repeat(auto-fill, minmax(200px, 1fr)); gap:10px; }
.tuile { border-radius:16px; padding:14px; display:flex; flex-direction:column; gap:10px; border:1px solid rgba(127,127,127,.22); background:var(--secondary-background-color, rgba(127,127,127,.06)); cursor:pointer; }
.tuile.chaude { border-color:rgba(255,138,61,.45); }
.tuile:focus-visible, .ligne-liste:focus-visible, .frise-ligne:focus-visible { outline:2px solid var(--primary-color); }
.tuile-haut { display:flex; align-items:center; gap:10px; }
.tuile-icone { width:36px; height:36px; border-radius:11px; display:flex; align-items:center; justify-content:center; flex:none; background:rgba(127,127,127,.14); color:var(--secondary-text-color); }
.tuile.chaude .tuile-icone { background:rgba(255,138,61,.16); }
.tuile-nom { min-width:0; }
.tuile-nom h3 { margin:0; font-size:14px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tuile-nom p { margin:0; font-size:12px; color:var(--secondary-text-color); }
.tuile-bas { display:flex; align-items:flex-end; justify-content:space-between; gap:8px; }
.droite { text-align:right; }
.consigne { font-size:14px; font-weight:600; color:#FF9A55; }
.jauge { height:5px; border-radius:3px; background:rgba(127,127,127,.2); overflow:hidden; }
.jauge div { height:100%; border-radius:3px; }
@keyframes flamme { 0%,100% { transform:scaleY(1); } 50% { transform:scaleY(1.14) translateY(-1px); } }
.flamme { transform-origin:50% 100%; animation:flamme 1.4s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) { .flamme { animation:none; } }
.liste { display:flex; flex-direction:column; }
.ligne-liste { display:flex; align-items:center; gap:10px; min-height:44px; padding:0 6px; border-bottom:1px solid rgba(127,127,127,.15); cursor:pointer; }
.ligne-liste .nom { font-weight:600; font-size:14px; } .valeur { font-weight:600; white-space:nowrap; }
.frise { display:flex; flex-direction:column; gap:10px; }
.frise-outils { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.defile { overflow-x:auto; }
.frise-grille { min-width:640px; display:flex; flex-direction:column; gap:2px; }
.frise-ligne { display:grid; grid-template-columns:minmax(120px, 190px) minmax(0, 1fr) 64px; gap:10px; align-items:center; min-height:44px; cursor:pointer; }
.frise-ligne.entete-frise { min-height:22px; border-bottom:1px solid rgba(127,127,127,.2); cursor:default; }
.frise-ligne .nom { font-size:13px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.frise-nom { display:flex; align-items:center; gap:8px; min-width:0; } .frise-nom > div { min-width:0; }
.graduations { position:relative; height:16px; } .graduations span { position:absolute; font-size:11px; color:var(--secondary-text-color); }
.frise-section { display:flex; align-items:baseline; gap:10px; padding-top:10px; } .frise-section h2 { margin:0; font-size:14px; }
.piste { position:relative; height:28px; border-radius:6px; background:rgba(127,127,127,.1); overflow:hidden; }
.plage { position:absolute; top:0; bottom:0; font-size:10px; color:#C9D1DC; padding:2px 5px; box-sizing:border-box; overflow:hidden; white-space:nowrap; border-right:1px solid rgba(0,0,0,.25); }
.horsgel { background:repeating-linear-gradient(45deg, rgba(127,127,127,.18) 0 4px, rgba(127,127,127,.06) 4px 8px); }
.chauffe { position:absolute; bottom:3px; height:9px; border-radius:3px; background:#E8553A; }
.maintenant { position:absolute; top:0; bottom:0; width:2px; background:var(--primary-text-color); }
.total { text-align:right; font-size:13px; font-weight:600; }
.couts { display:flex; flex-direction:column; gap:12px; }
.couts-totaux { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; }
.couts-totaux div { border:1px solid rgba(127,127,127,.22); border-radius:14px; padding:10px 12px; display:flex; flex-direction:column; }
.couts-totaux strong { font-size:20px; } .couts-totaux span { font-size:12px; color:var(--secondary-text-color); }
.hausse { color:#FF8F8F; } .baisse { color:#3DBE7A; }
.histogramme { width:100%; height:auto; } .histogramme text { font-size:10px; fill:var(--secondary-text-color); }
.histogramme text.montant { font-size:9px; font-weight:600; fill:var(--primary-text-color); } .histogramme text.gain { fill:#2E9E5B; }
.histogramme .axe { stroke:rgba(127,127,127,.4); stroke-width:1; } .histogramme rect:hover { opacity:.8; }
.legende { display:flex; gap:14px; flex-wrap:wrap; font-size:12px; color:var(--secondary-text-color); }
.legende span { display:flex; align-items:center; gap:6px; } .legende i { display:inline-block; width:20px; height:9px; border-radius:3px; }
.info { color:var(--secondary-text-color); padding:8px; }
.erreur { color:var(--error-color, #d32f2f); }
@media (max-width: 480px) { .entete-haut { padding:14px; } .grande-temp { font-size:22px; } .tuiles { grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); } }
`;

/**
 * Éditeur visuel de la carte (crayon dans Home Assistant).
 * Les chauffages proposés viennent de la commande « chauffage_sur_mesure/carte ».
 */
class ChauffageSurMesureCarteEditeur extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = normaliserConfig();
    this._disponibles = [];
  }

  setConfig(config) {
    this._brut = { ...config };
    this._config = normaliserConfig(config);
    this._afficher();
  }

  set hass(hass) {
    const premier = !this._hass;
    this._hass = hass;
    if (premier) {
      chargerLangue(hass, VERSION_CARTE).then(() => this._afficher());
      hass.callWS({ type: `${DOMAINE}/carte` }).then((d) => {
        this._disponibles = [
          ...(d.chauffages || []).map((c) => ({ entity: c.entity_id, nom: c.nom })),
          ...(d.quotidien || []).map((q) => ({ entity: q.entity_id, nom: q.nom })),
          ...(d.chauffages_hors_service || []).map((c) => ({ entity: c.entity_id, nom: tr("{nom} (hors service)", { nom: c.nom }) })),
        ];
        this._afficher();
      }).catch(() => {});
    }
  }

  /** Publie la configuration : Home Assistant met l'aperçu et le YAML à jour. */
  _publier() {
    const c = this._config;
    const sortie = { type: this._brut?.type || "custom:chauffage-sur-mesure-carte", titre: c.titre ?? "Chauffage", vue: c.vue,
      entete: c.entete, tuile: c.tuile, frise: c.frise, couts: c.couts, autres: c.autres };
    if (c.exclus.length) sortie.exclus = c.exclus;
    if (c.sections.length) {
      sortie.sections = c.sections.map((s) => ({
        titre: s.titre, ...(s.moyenne ? {} : { moyenne: false }), ...(s.replie ? { replie: true } : {}),
        chauffages: s.chauffages.map((x) => (x.nom ? { entity: x.entity, nom: x.nom } : x.entity)),
      }));
    }
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: sortie }, bubbles: true, composed: true }));
  }

  _modifier(action) {
    action(this._config);
    this._publier();
    this._afficher();
  }

  _afficher() {
    const c = this._config;
    const place = new Set(c.sections.flatMap((s) => s.chauffages.map((x) => x.entity)));
    const nomDe = (e) => this._disponibles.find((x) => x.entity === e)?.nom || e;
    const libres = this._disponibles.filter((x) => !place.has(x.entity) && !c.exclus.includes(x.entity));
    const sections = c.sections.map((s, i) => `
      <div class="bloc">
        <div class="ligne">
          <input type="text" value="${echapper(s.titre)}" data-section="${i}" data-cle="titre" aria-label="${tr("Titre de la section")}" class="large">
          <label><input type="checkbox" ${s.moyenne ? "checked" : ""} data-section="${i}" data-cle="moyenne">${tr("Moyenne")}</label>
          <label><input type="checkbox" ${s.replie ? "checked" : ""} data-section="${i}" data-cle="replie">${tr("Repliée")}</label>
          <button type="button" data-action="monter-section" data-i="${i}" aria-label="${tr("Monter la section")}" ${i === 0 ? "disabled" : ""}>▲</button>
          <button type="button" data-action="descendre-section" data-i="${i}" aria-label="${tr("Descendre la section")}" ${i === c.sections.length - 1 ? "disabled" : ""}>▼</button>
          <button type="button" data-action="retirer-section" data-i="${i}" aria-label="${tr("Supprimer la section")}">✕</button>
        </div>
        ${s.chauffages.map((x, j) => `<div class="ligne sous">
          <input type="text" value="${echapper(x.nom || "")}" placeholder="${echapper(nomDe(x.entity))}" data-section="${i}" data-chauffage="${j}" aria-label="${echapper(tr("Nom affiché pour {entite}", { entite: x.entity }))}" class="large">
          <span class="id">${echapper(x.entity)}</span>
          <button type="button" data-action="monter" data-i="${i}" data-j="${j}" aria-label="${tr("Monter")}" ${j === 0 ? "disabled" : ""}>▲</button>
          <button type="button" data-action="descendre" data-i="${i}" data-j="${j}" aria-label="${tr("Descendre")}" ${j === s.chauffages.length - 1 ? "disabled" : ""}>▼</button>
          <button type="button" data-action="retirer" data-i="${i}" data-j="${j}" aria-label="${tr("Retirer de la section")}">✕</button>
        </div>`).join("")}
        ${libres.length ? `<div class="ligne sous"><select data-ajout="${i}" aria-label="${tr("Chauffage à ajouter")}"><option value="">${tr("+ Ajouter un chauffage…")}</option>
          ${libres.map((x) => `<option value="${echapper(x.entity)}">${echapper(x.nom)} (${echapper(x.entity)})</option>`).join("")}</select></div>` : ""}
      </div>`).join("");
    const option = (k, l, actuel) => `<option value="${k}" ${k === actuel ? "selected" : ""}>${l}</option>`;
    this.shadowRoot.innerHTML = `<style>
      :host { display:block; } .ed { display:flex; flex-direction:column; gap:16px; }
      .cap { font-size:12px; font-weight:600; text-transform:uppercase; letter-spacing:.05em; color:var(--secondary-text-color); }
      .ligne { display:flex; align-items:center; gap:8px; flex-wrap:wrap; } .sous { padding-left:16px; }
      .coches { display:flex; flex-wrap:wrap; gap:4px 14px; }
      label { display:inline-flex; align-items:center; gap:6px; min-height:32px; font-size:14px; }
      input[type=text], select { min-height:36px; box-sizing:border-box; border-radius:8px; border:1px solid var(--divider-color,#888); background:var(--card-background-color); color:var(--primary-text-color); font:inherit; padding:0 8px; }
      .large { flex:1 1 180px; } .id { font-size:12px; color:var(--secondary-text-color); flex:1 1 160px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
      button { min-width:36px; min-height:36px; border-radius:8px; border:1px solid var(--divider-color,#888); background:transparent; color:var(--primary-text-color); cursor:pointer; font:inherit; }
      button[disabled] { opacity:.35; cursor:default; }
      .bloc { border:1px solid var(--divider-color,#888); border-radius:12px; padding:10px; display:flex; flex-direction:column; gap:6px; }
      .aide { font-size:12px; color:var(--secondary-text-color); margin:0; }
    </style>
    <div class="ed">
      <div class="ligne"><label>${tr("Titre")} <input type="text" data-cle-config="titre" value="${echapper(c.titre ?? tr("Chauffage"))}"></label>
        <label>${tr("Vue")} <select data-cle-config="vue">${VUES.map(([k, l]) => option(k, l, c.vue)).join("")}</select></label>
        <label>${tr("Entête")} <select data-cle-config="entete.style">${[["degrade", tr("Dégradé selon le mode")], ["sobre", tr("Sobre (couleurs du thème)")], ["aucun", tr("Sans entête")]].map(([k, l]) => option(k, l, c.entete.style)).join("")}</select></label>
        ${c.vue === "frise" ? `<label>${tr("Période")} <select data-cle-config="frise.periode">${PERIODES.map(([k, l]) => option(k, l, c.frise.periode)).join("")}</select></label>` : ""}
        ${c.vue === "couts" ? `<label>${tr("Période")} <select data-cle-config="couts.periode">${PERIODES_COUTS.map(([k, l]) => option(k, l, c.couts.periode)).join("")}</select></label>` : ""}</div>
      <div><span class="cap">${tr("Éléments de l'entête")}</span><div class="coches">
        ${ELEMENTS_ENTETE.map(([k, l]) => `<label><input type="checkbox" data-element="${k}" ${c.entete.elements.includes(k) ? "checked" : ""}>${l}</label>`).join("")}</div></div>
      <div><span class="cap">${tr("Tuiles")}</span><div class="coches">
        ${OPTIONS_TUILE.map(([k, l]) => `<label><input type="checkbox" data-tuile="${k}" ${c.tuile[k] ? "checked" : ""}>${l}</label>`).join("")}</div></div>
      <div class="ligne"><span class="cap" style="flex:1 1 auto">${tr("Sections et chauffages")}</span><button type="button" data-action="ajouter-section">${tr("+ Section")}</button></div>
      ${sections || `<p class="aide">${tr("Aucune section : tous les chauffages gérés sont affichés ensemble. Ajoutez des sections pour les regrouper, les renommer et les ordonner.")}</p>`}
      <label><input type="checkbox" data-cle-config="autres" ${c.autres ? "checked" : ""}>${tr("Section « Autres » pour les chauffages non placés")}</label>
      <div><span class="cap">${tr("Chauffages masqués sur cette carte")}</span><div class="coches">
        ${this._disponibles.map((x) => `<label><input type="checkbox" data-exclu="${echapper(x.entity)}" ${c.exclus.includes(x.entity) ? "checked" : ""}>${echapper(x.nom)}</label>`).join("") || `<span class="aide">${tr("Chargement de la liste…")}</span>`}</div>
        <p class="aide">${tr("Coché : le chauffage n'apparaît dans aucune vue de cette carte (tuiles, liste, frise, automate). L'intégration continue de le piloter.")}</p></div>
    </div>`;
    const racine = this.shadowRoot;
    racine.querySelectorAll("[data-cle-config]").forEach((el) => el.addEventListener("change", () => this._modifier((cfg) => {
      const valeur = el.type === "checkbox" ? el.checked : el.value;
      const chemin = el.dataset.cleConfig.split(".");
      if (chemin.length === 2) cfg[chemin[0]][chemin[1]] = valeur; else cfg[chemin[0]] = valeur;
    })));
    racine.querySelectorAll("[data-element]").forEach((el) => el.addEventListener("change", () => this._modifier((cfg) => {
      const k = el.dataset.element;
      cfg.entete.elements = el.checked
        ? ELEMENTS_ENTETE.map(([x]) => x).filter((x) => x === k || cfg.entete.elements.includes(x))
        : cfg.entete.elements.filter((x) => x !== k);
    })));
    racine.querySelectorAll("[data-exclu]").forEach((el) => el.addEventListener("change", () => this._modifier((cfg) => {
      const e = el.dataset.exclu;
      cfg.exclus = el.checked ? [...new Set([...cfg.exclus, e])] : cfg.exclus.filter((x) => x !== e);
    })));
    racine.querySelectorAll("[data-tuile]").forEach((el) => el.addEventListener("change", () => this._modifier((cfg) => { cfg.tuile[el.dataset.tuile] = el.checked; })));
    racine.querySelectorAll("[data-section][data-cle]").forEach((el) => el.addEventListener("change", () => this._modifier((cfg) => {
      cfg.sections[Number(el.dataset.section)][el.dataset.cle] = el.type === "checkbox" ? el.checked : el.value;
    })));
    racine.querySelectorAll("[data-chauffage]").forEach((el) => el.addEventListener("change", () => this._modifier((cfg) => {
      const x = cfg.sections[Number(el.dataset.section)].chauffages[Number(el.dataset.chauffage)];
      if (el.value.trim()) x.nom = el.value.trim(); else delete x.nom;
    })));
    racine.querySelectorAll("[data-ajout]").forEach((el) => el.addEventListener("change", () => {
      if (!el.value) return;
      this._modifier((cfg) => { cfg.sections[Number(el.dataset.ajout)].chauffages.push({ entity: el.value }); });
    }));
    const echanger = (liste, a, b) => { [liste[a], liste[b]] = [liste[b], liste[a]]; };
    racine.querySelectorAll("[data-action]").forEach((el) => el.addEventListener("click", () => this._modifier((cfg) => {
      const i = Number(el.dataset.i); const j = Number(el.dataset.j);
      switch (el.dataset.action) {
        case "ajouter-section": cfg.sections.push({ titre: tr("Nouvelle section"), moyenne: true, replie: false, chauffages: [] }); break;
        case "retirer-section": cfg.sections.splice(i, 1); break;
        case "monter-section": echanger(cfg.sections, i, i - 1); break;
        case "descendre-section": echanger(cfg.sections, i, i + 1); break;
        case "monter": echanger(cfg.sections[i].chauffages, j, j - 1); break;
        case "descendre": echanger(cfg.sections[i].chauffages, j, j + 1); break;
        case "retirer": cfg.sections[i].chauffages.splice(j, 1); break;
        default:
      }
    })));
  }
}

// Déclarations protégées : le script peut être chargé deux fois (cache du navigateur).
if (!customElements.get("chauffage-sur-mesure-carte-editeur")) {
  customElements.define("chauffage-sur-mesure-carte-editeur", ChauffageSurMesureCarteEditeur);
}
if (!customElements.get("chauffage-sur-mesure-carte")) {
  customElements.define("chauffage-sur-mesure-carte", ChauffageSurMesureCarte);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "chauffage-sur-mesure-carte",
    name: "Chauffage intelligent sur mesure",
    description: "Mode, Tempo, presence, heating sections, daily timeline, costs, relay view.",
    preview: true,
  });
  console.info(`Chauffage intelligent sur mesure : carte ${VERSION_CARTE} chargée`);
}
// 0.22.0 : l'ancien nom de la carte (avant le renommage de l'intégration) reste reconnu,
// pour que les tableaux de bord existants (custom:chauffage-intelligent-carte) continuent d'afficher la carte.
if (!customElements.get("chauffage-intelligent-carte")) {
  customElements.define("chauffage-intelligent-carte", class extends ChauffageSurMesureCarte {});
}
