/**
 * Chauffage intelligent sur mesure — panneau de configuration (barre latérale de Home Assistant).
 *
 * Composant web autonome, sans dépendance ni étape de compilation.
 * - Lecture : commande WebSocket « chauffage_sur_mesure/lire ».
 * - Enregistrement : commande WebSocket « chauffage_sur_mesure/enregistrer »
 *   (configuration complète, validée côté serveur).
 *
 * Fonctionnement : la configuration est copiée en mémoire (this._config), chaque
 * modification la change puis redessine le panneau ; rien n'est enregistré tant
 * que l'utilisateur n'a pas cliqué sur « Enregistrer ».
 *
 * Les onglets suivent l'ordre de configuration du cahier des charges.
 */

/** Version de ce fichier : doit être égale à celle de manifest.json (vérifié par les tests). */
const VERSION_PANNEAU = "0.24.1";
// 0.24.0 : couleurs de l'étiquette énergie (A vert foncé → G rouge)
const COULEURS_CLASSES = ["#009C6D", "#52B153", "#A5CC74", "#F4E70F", "#F0B50F", "#EB8235", "#D7221F"];

/**
 * 0.20.3 : rechargement automatique après une mise à jour. Le navigateur garde l'ancien code
 * (et l'ancienne icône) tant que la page n'est pas rechargée ; dès que la version installée
 * diffère de la version chargée, la page est rechargée une seule fois par version (mémorisé
 * pour la session, afin de ne jamais boucler si le serveur sert encore l'ancien fichier).
 * Renvoie true si le rechargement est lancé.
 */
function rechargerSiPerime(installee, chargee, permis = true) {
  if (!installee || installee === chargee || !permis) return false;
  const cle = `chauffage_sur_mesure_rechargement_${installee}`;
  try {
    if (window.sessionStorage.getItem(cle)) return false;
    window.sessionStorage.setItem(cle, "1");
  } catch (_erreur) {
    return false; // stockage refusé : on laisse le bandeau d'avertissement
  }
  console.info(`Chauffage intelligent sur mesure : version ${installee} installée, ${chargee} en cache — rechargement de la page`);
  // Point d'accroche pour les tests (jsdom ne sait pas recharger une page)
  (window.chauffageSurMesureRecharger || (() => window.location.reload()))();
  return true;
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

/** Sous-onglets de l'onglet Énergie : [identifiant, libellé]. */
// Sous-onglets de l'onglet Surplus solaire (0.16.5)
const SOUS_ONGLETS_SOLAIRE = traduitPaires([
  ["etat", n_("En ce moment")],
  ["source", n_("Source et réglages")],
  ["cascade", n_("Équipements")],
  ["chauffe_eau", n_("Chauffe-eau")],
  ["prevision", n_("Prévisions")],
]);

const SOUS_ONGLETS_ENERGIE = traduitPaires([
  ["synthese", n_("Synthèse")],
  ["solaire", n_("Gains solaires")],
  ["electrique", n_("Chauffages électriques")],
  ["stocks", n_("Stocks de combustible")],
  ["prix", n_("Prix de l'électricité")],
  ["bilan", n_("Maison et bilan")],
]);

/** Identifiant d'une pièce d'après son nom (« Couloir Rdc » -> « couloir_rdc »), comme logique/bilan.py. */
function identifiantPiece(nom) {
  return (nom || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, " ").trim().split(/\s+/).filter(Boolean).join("_") || "piece";
}

/** Pièces proposées d'après les zones HA des chauffages ; garde la surface et la référence des pièces de même nom. */
function proposerPieces(zones, anciennes = []) {
  const pieces = new Map();
  for (const [entite, zone] of Object.entries(zones)) {
    const nom = zone || entite.split(".")[1].replace(/_/g, " ");
    const id = identifiantPiece(nom);
    if (!pieces.has(id)) {
      const ancienne = anciennes.find((p) => p.id === id);
      pieces.set(id, { id, nom, surface_m2: ancienne?.surface_m2 || 0, temperature: ancienne?.temperature || "", chauffages: [] });
    }
    pieces.get(id).chauffages.push(entite);
  }
  return [...pieces.values()];
}

const JOURS = traduit([n_("Lundi"), n_("Mardi"), n_("Mercredi"), n_("Jeudi"), n_("Vendredi"), n_("Samedi"), n_("Dimanche")]);
const JOURS_COURTS = traduit([n_("Lun"), n_("Mar"), n_("Mer"), n_("Jeu"), n_("Ven"), n_("Sam"), n_("Dim")]);
const SAISONS_BRUTES = [["winter", n_("Hiver")], ["spring", n_("Printemps")], ["summer", n_("Été")], ["autumn", n_("Automne")]];
const SAISONS = traduitPaires(SAISONS_BRUTES);
const NOMS_SAISONS = traduit(Object.fromEntries(SAISONS_BRUTES));
const MODES_HVAC = traduitPaires([["heat", n_("Chauffage")], ["cool", n_("Climatisation")], ["off", n_("Arrêt")]]);
const ONGLETS = traduitPaires([
  ["general", n_("Général")],
  ["presence", n_("Présence et modes")],
  ["plannings", n_("Plannings")],
  ["saisons", n_("Saisons")],
  ["modeles", n_("Modèles")],
  ["ouvertures", n_("Ouvertures")],
  ["solaire", n_("Surplus solaire")],
  ["chauffages", n_("Chauffages")],
  ["energie", n_("Énergie")],
  ["analyse", n_("Analyse")],
  ["journal", n_("Journal")],
  ["a_propos", n_("À propos")],
]);

/**
 * Droits des utilisateurs (0.19.0). Le serveur vérifie chaque commande ; le panneau se
 * contente de griser ce que le profil ne permet pas de changer.
 */
const ONGLETS_PLANNINGS = ["plannings", "saisons", "modeles"]; // modifiables par un gestionnaire
/** Actions qui ne modifient pas la configuration : toujours permises. */
const ACTIONS_LIBRES = new Set(["onglet", "energie-vue", "solaire-vue", "recharger", "analyse-periode", "analyser", "simuler",
  "analyse-evenement", "exporter-enregistreur", "choisir-chauffage", "choisir-jour", "choisir-modele",
  "choisir-planning", "choisir-programme", "enregistrer", "annuler", "ouvrir-entite"]);
/** Actions immédiates sur un équipement : droit « modes ». */
const ACTIONS_MODES = new Set(["forcer-relais", "arreter-forcage"]);
/** Ce que permet chaque profil (affiché dans l'onglet Général). */
const DESCRIPTION_PROFILS = traduit({
  lecture: n_("Voit la carte du tableau de bord, sans rien pouvoir changer ni voir les coûts."),
  utilisateur: n_("Lecture + change le mode (Automatique, Présent forcé, Invité, Arrêt), force le chauffe-eau, voit les coûts."),
  superviseur: n_("Utilisateur + ouvre ce panneau en lecture seule (analyse, énergie, journal)."),
  gestionnaire: n_("Superviseur + modifie les plannings, les saisons et les modèles (plages et consignes)."),
  administrateur: n_("Tout, y compris les réglages et les droits. Les administrateurs de Home Assistant ont toujours ce profil."),
});

/** Énergie : stocks de combustible (énergie -> unité, conditionnement par défaut). */
const ENERGIES_STOCK = {
  pellets: { nom: n_("Pellets"), unite: "kg", conditionnement: "sac", qte: 15, taux: 1.6 },
  fuel: { nom: n_("Fuel"), unite: "L", conditionnement: "", qte: 0, taux: 2 },
};

/** Stock par défaut pour une énergie. */
function stockDefaut(energie, id) {
  const e = ENERGIES_STOCK[energie];
  return { id, nom: tr(e.nom), energie, conditionnement: e.conditionnement, conditionnement_qte: e.qte,
    quantite_depart: 0, date_depart: new Date().toISOString().slice(0, 10), consomme_avant: 0, moyenne_initiale: 0,
    fin_saison: "", seuil_alerte: 0, prix_unitaire: 0, livraisons: [], inventaires: [], consommateurs: [] };
}

/**
 * Consommateur par défaut d'un stock, selon l'entité choisie : thermostat en chauffe
 * (climate), entité à « on » (switch…), ou état d'un capteur texte (ex. état du poêle
 * à « chauffe », avec un taux par état).
 */
function consommateurDefaut(entityId, energie, etatActuel = null) {
  const taux = ENERGIES_STOCK[energie]?.taux ?? 1;
  const base = { entity_id: entityId, nom: "", mode: "taux", taux_h: taux, declencheur: "thermostat", thermostats: [],
    entite: "", seuil_w: 0, etats: {}, compteur: "" };
  if (entityId.startsWith("climate.")) return base;
  const numerique = etatActuel !== null && etatActuel !== "" && Number.isFinite(Number(etatActuel));
  if (entityId.startsWith("sensor.") && !numerique) return { ...base, declencheur: "etat", etats: { chauffe: taux } };
  return { ...base, declencheur: "entite", entite: entityId };
}

/** Déclencheurs du fonctionnement d'un consommateur (mode taux horaire). */
const DECLENCHEURS_CONSO = traduitPaires([
  ["thermostat", n_("son thermostat est en chauffe")],
  ["thermostats", n_("l'un de plusieurs thermostats est en chauffe (un appareil pour plusieurs zones)")],
  ["etat", n_("l'état d'un capteur de l'appareil (ex. « chauffe »), avec un taux par état")],
  ["entite", n_("une entité est à « on » (ou au-dessus d'une puissance)")],
]);

/** Auteur de l'intégration (onglet « À propos »). */
const AUTEUR = "Eric";

/** Synthèse des fonctionnalités (onglet « À propos ») : [domaine, [fonctionnalités]]. */
const FONCTIONNALITES = [
  [n_("Plannings et saisons"), [
    n_("Plannings hebdomadaires à la minute, plages copiables d'un jour à l'autre"),
    n_("Programmes saisonniers et modèles (consignes et modes par saison)"),
    n_("Saison lue sur une entité Home Assistant, heure simulée pour les essais"),
  ]],
  [n_("Présence et modes"), [
    n_("Modes Automatique, Présent forcé (jusqu'à minuit), Invité (durée réglable) et Arrêt verrouillé"),
    n_("Présence par personnes suivies, rayon et délai d'absence ; anticipation du retour"),
    n_("Interrupteurs physiques (impulsion ou bascule) pour changer de mode"),
  ]],
  [n_("Conditions de chauffe"), [
    n_("Tempo EDF : grille Actif / Coupé par couleur et heures creuses / pleines"),
    n_("Température extérieure par saison, avec hystérésis et confirmation"),
    n_("Fenêtres et portes : hors-gel ou arrêt après un délai"),
    n_("Cycles des poêles (démarrage, arrêt, marches minimales), gel après chute brutale"),
  ]],
  [n_("Surplus solaire"), [
    n_("Cascade d'équipements par ordre de priorité, mesure par injection ou estimation"),
    n_("Batterie : charge minimale, charge comptée comme surplus ; interrupteur général par équipement"),
    n_("Fils pilotes : marche seulement au-dessus du hors-gel ou pendant le surplus"),
    n_("Chauffe-eau électrique ou thermodynamique : durée par jour, rattrapage décalé en heures creuses, indicateur de température d'eau"),
  ]],
  [n_("Suivi"), [
    n_("Carte de tableau de bord configurable : sections, frise de la journée, liste"),
    n_("Journal des décisions, entités de mode et capteurs, raisons affichées pour chaque chauffage"),
    n_("Configuration entièrement depuis ce panneau, sans YAML"),
  ]],
];
const LIBELLES_EFFECTIFS = traduit({ arret: n_("Arrêt"), absent: n_("Absent"), present: n_("Présent") });
/** Modes qu'un interrupteur physique peut demander (jamais Arrêt : réservé à un utilisateur identifié). */
const MODES_INTERRUPTEUR = traduitPaires([["automatique", n_("Automatique")], ["present_force", n_("Présent forcé")], ["invite", n_("Invité")]]);
const COULEURS_TEMPO = traduitPaires([["bleu", n_("Bleu"), "#3E7BFA"], ["blanc", n_("Blanc"), "#E8EAED"], ["rouge", n_("Rouge"), "#E5484D"]]);
const CRITERES = traduitPaires([["aucun", n_("Pas de condition")], ["inferieur", n_("Inférieure à")], ["superieur", n_("Supérieure à")], ["entre", n_("Entre")]]);

/** Quand l'actionneur (fil pilote) est mis en marche. */
const MARCHES_ACTIONNEUR = traduitPaires([
  ["chauffe", n_("Quand la consigne dépasse le hors-gel (recommandé)")],
  ["solaire", n_("Seulement pendant le surplus solaire")],
  ["decision", n_("Dès que le chauffage n'est pas à l'arrêt (même à la consigne hors-gel)")],
]);

/** Nombre de choix à partir duquel une liste déroulante reçoit sa zone de recherche intégrée. */
const SEUIL_RECHERCHE = 8;

/** Réglages « chauffe-eau » par défaut d'un relais : pas chauffe-eau, durée 0 h (inactive). */
function quotidienDefaut() {
  return { chauffe_eau: false, type_chauffe_eau: "electrique", duree_h: 0, plafonner_solaire: true,
    complement_hc: true, decalage_hc_min: 0, controle_min: 5, heure_debut_journee: "06:00", indicateur: "",
    indicateur_eau_chaude: "on", temperature_max: 60, hysteresis: 5, marche_min_min: 0, arret_min_min: 0 };
}

/** Durées minimales proposées selon le type de chauffe-eau (pompe à chaleur : pas de cycles courts). */
const CYCLES_CHAUFFE_EAU = { electrique: [0, 0], thermodynamique: [30, 15] };

/**
 * Valeurs qu'un interrupteur peut envoyer : types d'événement (event), options
 * (select, input_select) ou on / off (switch, binary_sensor, input_boolean, light).
 * Liste vide si on ne peut pas les connaître (capteur texte) : saisie libre.
 */
function valeursInterrupteur(hass, entityId) {
  const etat = hass.states[entityId];
  if (entityId.startsWith("event.")) return etat?.attributes.event_types || [];
  if (etat?.attributes.options) return etat.attributes.options;
  return ["switch", "binary_sensor", "input_boolean", "light"].includes(entityId.split(".")[0]) ? ["on", "off"] : [];
}

/**
 * Offres Tempo (0.20.1) : les jours de couleur viennent de RTE, seules les heures creuses et les
 * prix changent. Choisir une offre préremplit ces réglages (toujours modifiables ensuite).
 */
const OFFRES_TEMPO = {
  edf_tempo: { nom: n_("EDF Tempo (tarif réglementé)"), hc_debut: "22:00", hc_fin: "06:00", debut_jour: "06:00", prix_auto: true },
  octopus_octotempo: { nom: "Octopus Energy OctoTempo", hc_debut: "21:00", hc_fin: "07:00", debut_jour: "06:00", prix_auto: false },
  perso: { nom: n_("Autre offre (réglages libres)") },
};

/** Complète les réglages généraux et les chauffages (configuration d'une version antérieure). */
function completerConfiguration(config) {
  config.droits ??= { defaut: "utilisateur", utilisateurs: {} }; // 0.19.0
  config.droits.utilisateurs ??= {};
  const r = (config.reglages ??= {});
  r.personnes ??= [];
  r.interrupteurs ??= [];
  r.delai_absence_min ??= 30;
  r.entite_tempo_couleur ??= "sensor.rte_tempo_couleur_actuelle";
  r.entite_tempo_hc ??= "binary_sensor.rte_tempo_heures_creuses";
  r.ignorer_tempo ??= false;
  r.tempo_indisponible_vrai ??= true;
  // 0.20.0 : source Tempo (capteurs Home Assistant ou service en ligne intégré)
  r.tempo = { source: "capteurs", url: "https://www.api-couleur-tempo.fr/api", offre: "edf_tempo", hc_debut: "22:00", hc_fin: "06:00", debut_jour: "06:00",
    heure_publication: "11:00", intervalle_min: 60, reessai_min: 15, prix_auto: true, ...(r.tempo || {}) };
  r.entite_temp_ext ??= "sensor.temperature_exterieure";
  r.temp_ext_hysteresis ??= 0.5;
  r.temp_ext_delai_min ??= 10;
  r.temp_ext_indisponible_vrai ??= true;
  r.chute_seuil ??= 1.5;
  r.chute_gel_min ??= 15;
  r.delai_echo_s ??= 120;
  r.entite_heure_simulee ??= "";
  r.ouvertures = { actif: false, delai_ouverture_min: 2, delai_fermeture_min: 1, ...(r.ouvertures || {}) };
  r.solaire = {
    actif: false, source: "injection", entite_reseau: "", reseau_positif_soutirage: true, entite_production: "",
    facteur_production: 1, entite_consommation: "", entite_batterie_puissance: "", entite_batterie_soc: "", soc_min: 90,
    marge_w: 200, delai_activation_min: 5, delai_desactivation_min: 3, intervalle_activation_min: 1, repos_min: 5,
    mode_cascade: "saut", delai_retour_min: 5, marche_min_delogement_min: 10, seuil_satisfait_pct: 10, delai_satisfait_min: 5,
    lissage_min: 3, tampon_soc: 85, tampon_max_w: 1500, tampon_duree_min: 15,
    autoriser_absent: false, entite_autorisation: "", ...(r.solaire || {}),
  };
  r.anticipation = { historique_jours: 21, retours_min: 3, retard_max_min: 60, ...(r.anticipation || {}) };
  for (const p of r.personnes) {
    p.anticipation ??= false;
    p.seuil_anticipation_km ??= null;
    p.heures_retour ??= {};
    p.preferer_manuel ??= false;
  }
  config.relais ??= [];
  config.relais.forEach((x) => {
    x.solaire = { ...participationDefaut(true), ...(x.solaire || {}) };
    x.forcage_min ??= 60; // 0.14.3 : forçage
    x.forcage_fin_chaude ??= true;
    // Chauffe-eau : reprise des versions ≤ 0.7.2 (un relais avec une durée quotidienne
    // devient le chauffe-eau ; l'ancien « capteur de chauffe » n'est pas repris).
    const ancien = x.quotidien || {};
    x.quotidien = { ...quotidienDefaut(), ...ancien, chauffe_eau: ancien.chauffe_eau ?? (ancien.duree_h > 0) };
    delete x.quotidien.entite_chauffe;
    delete x.quotidien.eau_chaude_apres_min;
  });
  (config.chauffages ??= []).forEach(completerChauffage);
  // Prévision solaire calibrée et mode vacances (0.12.0)
  config.prevision = { actif: false, entite_prevision_jour: "", entite_prevision_demain: "", entite_production_possible: "",
    mode_conso: "puissance", conso_maison_w: 600, conso_maison_kwh: 3, batterie_kwh: 0, marge_pct: 20, ...(config.prevision || {}) };
  // Prévision courte +4 h et enregistreur d'analyse (0.14.0)
  config.prevision_courte = { actif: false, inclinaison: 45, orientation: 235, puissance_crete_w: 10000,
    entite_courbe: "", entite_courbe_demain: "", ...(config.prevision_courte || {}) };
  config.enregistreur_jours ??= 14;
  // Bilan énergétique (0.14.1)
  const bilan = config.bilan || {};
  config.bilan = { actif: true, surface_m2: 0, detail_jours: 31, annees: 5, ...bilan,
    surfaces: { ...(bilan.surfaces || {}) }, pieces: (bilan.pieces || []).map((p) => ({ surface_m2: 0, temperature: "", ...p, chauffages: [...(p.chauffages || [])] })),
    rendements_chauffages: { ...(bilan.rendements_chauffages || {}) },
    pci: { pellets: 4.8, fuel: 10, ...(bilan.pci || {}) }, rendements: { pellets: 0.87, fuel: 0.85, ...(bilan.rendements || {}) },
    // 0.16.1 : auxiliaires, zones du poêle, apports gratuits
    auxiliaires: (bilan.auxiliaires || []).map((a) => ({ chauffage: "", ...a })),
    zones_combustible: Object.fromEntries(Object.entries(bilan.zones_combustible || {}).map(([k, v]) => [k, [...v]])),
    demandes: { ...(bilan.demandes || {}) }, entite_conso_maison: bilan.entite_conso_maison || "", entite_production: bilan.entite_production || "",
    part_electromenager: bilan.part_electromenager ?? 0.8, occupant_w: bilan.occupant_w ?? 80,
    variation_int_max: bilan.variation_int_max ?? 0.5,
    // 0.24.0 : repère de performance
    dju_saison: bilan.dju_saison ?? 2300, coef_ep_elec: bilan.coef_ep_elec ?? 0, coef_ep_combustible: bilan.coef_ep_combustible ?? 1,
    seuils_classes: [...(bilan.seuils_classes || [70, 110, 180, 250, 330, 420])] };
  config.vacances = { actif: false, source: "calendrier", entite_calendrier: "", mot_cle: "", periodes: [], anticipation_h: 6,
    suspendre_chauffe_eau: true, ...(config.vacances || {}) };
  // Énergie : prix du kWh (capteur, grille Tempo, prix de base)
  const prix = config.electricite || {};
  config.electricite = { entite_prix: prix.entite_prix || "", prix_base: prix.prix_base || 0, appareils: prix.appareils || [],
    entite_reseau: prix.entite_reseau || "", entite_batterie: prix.entite_batterie || "", entite_pv: prix.entite_pv || "",
    rendement_batterie: prix.rendement_batterie ?? 0.85,
    tarifs: Object.fromEntries(["bleu", "blanc", "rouge"].map((k) => [k, { hc: prix.tarifs?.[k]?.hc || 0, hp: prix.tarifs?.[k]?.hp || 0 }])) };
  // Énergie : stocks de combustible et leurs consommateurs
  config.stocks = (config.stocks ??= []).map((st) => ({ ...stockDefaut(st.energie || "pellets", st.id), ...st,
    livraisons: st.livraisons || [], inventaires: st.inventaires || [], consommateurs: (st.consommateurs || []).map((c) => ({ ...consommateurDefaut(c.entity_id, st.energie), ...c })) }));
  // Rangs de la cascade renumérotés 1, 2, 3… (d'anciennes versions pouvaient laisser des doublons)
  [...config.chauffages, ...config.relais].filter((x) => x.solaire.participe)
    .sort((a, b) => a.solaire.rang - b.solaire.rang)
    .forEach((x, i) => { x.solaire.rang = i + 1; });
  return config;
}

/** Complète un chauffage avec les réglages du lot 2 absents (anciennes configurations). */
function completerChauffage(ch) {
  ch.tempo_actif ??= false;
  if (ch.tempo_secours === undefined) ch.tempo_secours = null; // 0.20.0 : null = réglage général
  ch.tempo_grille ??= {};
  for (const [couleur] of COULEURS_TEMPO) {
    ch.tempo_grille[couleur] ??= {};
    ch.tempo_grille[couleur].hc ??= true;
    ch.tempo_grille[couleur].hp ??= true;
  }
  ch.temp_ext ??= {};
  for (const cle of ["duree_demarrage", "duree_arret", "marche_min", "arret_min"]) ch[cle] ??= 0;
  ch.ouvertures ??= [];
  ch.actionneur ??= null;
  ch.solaire = { ...participationDefaut(false), ...(ch.solaire || {}) };
  ch.preavance_min ??= 60;
  ch.suit_absence ??= true;
  return ch;
}

/** Participation à la cascade solaire par défaut (lot 3). */
function participationDefaut(participe) {
  return { participe, rang: 1, puissance_w: 1000, mode_consigne: "bonus", consigne_surplus: 22, bonus: 2, consigne_max: 24, consigne_min: 22, leve_conditions: false,
    suit_autorisation: true, entite_puissance: "" };
}

/*
 * Brouillon gardé au niveau du module : si l'on quitte le panneau (autre page de
 * Home Assistant) sans enregistrer, les modifications sont retrouvées au retour,
 * tant que la configuration enregistrée n'a pas changé entre-temps.
 */
let BROUILLON = null; // { original: JSON enregistré, config: copie modifiée }
let DERNIER_ENREGISTREMENT = null; // Date du dernier enregistrement réussi

/** Échappe un texte pour l'insérer dans du HTML. */
function esc(valeur) {
  return String(valeur ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

/** Minutes depuis minuit → « 06:30 » (valeur d'un champ heure). */
function versHeure(minutes) {
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

/** Minutes depuis minuit → « 06h30 » (texte affiché). */
function texteHeure(minutes) {
  return versHeure(minutes).replace(":", "h");
}

/** « 06:30 » → minutes depuis minuit (null si invalide). */
function depuisHeure(texte) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(texte || "");
  if (!m) return null;
  const minutes = Number(m[1]) * 60 + Number(m[2]);
  return minutes >= 0 && minutes < 1440 ? minutes : null;
}

/** Couleur d'une consigne, du bleu (froid) à l'orange (chaud). */
function couleur(temperature) {
  if (temperature >= 21) return "#E8553A";
  if (temperature >= 20) return "#F2733A";
  if (temperature >= 19) return "#F2913B";
  if (temperature >= 18) return "#D9A441";
  if (temperature >= 17) return "#5B8DEF";
  return "#4A6FD6";
}

/** Couleur d'une plage : gris pour une plage d'arrêt (0.16.7), sinon selon la consigne. */
function couleurPlage(plage) {
  return plage.arret ? "#5B6577" : couleur(plage.temperature);
}

/** Texte court d'une plage : « Arrêt » ou « 19,5° ». */
function textePlage(plage) {
  return plage.arret ? tr("Arrêt") : `${Number(plage.temperature).toLocaleString(LOCALE())}°`;
}

/** Identifiant technique à partir d'un nom, rendu unique dans la liste existante. */
function nouvelId(nom, existants) {
  const base = (nom || "element").normalize("NFD").replace(/[̀-ͯ]/g, "")
    .toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "element";
  let id = base;
  let n = 2;
  while (existants.includes(id)) id = `${base}_${n++}`;
  return id;
}

/** Erreurs d'une journée de plages : tableau d'un message (ou "") par plage. */
function erreursPlages(plages) {
  return plages.map((p, i) => {
    if (i === 0) return p.debut === 0 ? "" : tr("La première plage doit commencer à 00h00.");
    const precedente = plages[i - 1].debut;
    if (p.debut === precedente) return tr("Deux plages ne peuvent pas avoir la même heure.");
    if (p.debut < precedente) return tr("Cette heure doit être après {heure}.", { heure: texteHeure(precedente) });
    return "";
  });
}

/** Charge la police Inter des maquettes (une fois par page ; sans réseau : police système). */
function chargerPolice() {
  if (document.getElementById("chauffage-sur-mesure-police")) return;
  const lien = document.createElement("link");
  lien.id = "chauffage-sur-mesure-police";
  lien.rel = "stylesheet";
  lien.href = "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap";
  document.head.appendChild(lien);
}

class ChauffageSurMesurePanneau extends HTMLElement {
  /** Initialise l'état du panneau. */
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    chargerPolice();
    this._onglet = "plannings";
    this._config = null; // copie modifiable
    this._original = ""; // configuration enregistrée (JSON), pour savoir s'il y a des changements
    this._etat = null; // réponse de « lire » (modes, décisions, journal)
    this._sel = { planning: null, jour: 0, programme: null, modele: null, chauffage: null };
    // 0.17.0 : lien direct depuis la carte « automate » (?onglet=…&chauffage=…&rubrique=…)
    this._rubrique = null;
    this._surLien = () => { if (this._lireLien()) this._rendre(); };
    this._energieVue = "synthese"; // sous-onglet de l'onglet Énergie
    this._solaireVue = "etat"; // sous-onglet de l'onglet Surplus solaire (0.16.5)
    this._message = null; // { type: "ok" | "erreur", texte }
    this._enCours = false;
    this._occupe = new Set(); // actions longues en cours (bouton animé, second clic ignoré)
    this._analyse = { periode: "7j", reference: "precedente", debut: "", fin: "", resultat: null, evenement: null }; // 0.16.0
    this._simulation = { ecart: -1, piece: "", resultat: null }; // 0.23.0 : simulateur de coût
    this.shadowRoot.addEventListener("click", (e) => this._surClic(e));
    // Lignes cliquables (événements de l'analyse) : Entrée ou Espace au clavier
    this.shadowRoot.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.matches?.('tr[role="button"][data-action]')) { e.preventDefault(); this._surClic(e); }
    });
    this.shadowRoot.addEventListener("change", (e) => this._surChangement(e));
    // 0.16.7 : pas de redessin pendant un clic. Les capteurs de l'intégration changent souvent
    // (surplus, puissances) et chaque relecture redessinait le panneau : un clic dont le bouton
    // était remplacé entre l'appui et le relâchement était perdu (✕ d'une plage, case Arrêt…).
    this._pointeurEnfonce = false;
    this._rendreEnAttente = false;
    this.shadowRoot.addEventListener("pointerdown", () => { this._pointeurEnfonce = true; });
    this._relacher = () => {
      if (!this._pointeurEnfonce) return;
      this._pointeurEnfonce = false;
      // Le clic part juste après le relâchement : le redessin en attente passe ensuite.
      if (this._rendreEnAttente) setTimeout(() => this._rendreSiLibre(), 80);
    };
    // Cascade solaire : ordre des équipements par cliquer-glisser.
    this.shadowRoot.addEventListener("dragstart", (e) => this._surGlisser(e));
    this.shadowRoot.addEventListener("dragover", (e) => this._surSurvol(e));
    this.shadowRoot.addEventListener("drop", (e) => this._surDepot(e));
    this.shadowRoot.addEventListener("dragend", () => this._finGlisser());
    // Avertit avant de fermer ou recharger l'onglet du navigateur avec des modifications en attente.
    this._avantFermeture = (e) => {
      if (this._modifie) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
  }

  /** Branché sur la page : surveille la fermeture du navigateur. */
  connectedCallback() {
    this._lireLien();
    window.addEventListener("location-changed", this._surLien);
    window.addEventListener("beforeunload", this._avantFermeture);
    window.addEventListener("pointerup", this._relacher, true);
    window.addEventListener("pointercancel", this._relacher, true);
    // Les décisions, la présence et le journal sont relus toutes les 20 s.
    this._minuteur = setInterval(() => this._rafraichirEtat(), 20000);
  }

  /**
   * Lien direct (0.17.0) : la carte « automate » ouvre le panneau sur l'onglet, l'élément
   * et la rubrique de la condition cliquée, par exemple
   * /chauffage-sur-mesure?onglet=chauffages&chauffage=climate.x&rubrique=tempo.
   * Les paramètres sont retirés de l'adresse une fois lus. Renvoie true s'il y en avait.
   */
  _lireLien() {
    const p = new URLSearchParams(window.location.search);
    const onglet = p.get("onglet");
    if (!onglet || !ONGLETS.some(([id]) => id === onglet)) return false;
    this._onglet = onglet;
    for (const cle of ["chauffage", "planning", "modele", "programme"]) if (p.get(cle)) this._sel[cle] = p.get(cle);
    if (p.get("jour") !== null) this._sel.jour = Math.min(6, Math.max(0, Number(p.get("jour")) || 0));
    this._rubrique = p.get("rubrique");
    this._message = null;
    history.replaceState(history.state, "", window.location.pathname);
    return true;
  }

  /** Fait défiler jusqu'à la rubrique demandée par un lien et la met en évidence. */
  _allerRubrique() {
    if (!this._rubrique || !this._config) return;
    const cible = this.shadowRoot.querySelector(`[data-rubrique="${this._rubrique}"]`);
    this._rubrique = null;
    if (!cible) return;
    cible.scrollIntoView?.({ block: "center" });
    cible.classList.add("rubrique-visee");
    setTimeout(() => cible.classList.remove("rubrique-visee"), 2500);
  }

  /** Retiré de la page (changement de page Home Assistant) : le brouillon reste en mémoire. */
  disconnectedCallback() {
    window.removeEventListener("location-changed", this._surLien);
    window.removeEventListener("beforeunload", this._avantFermeture);
    window.removeEventListener("pointerup", this._relacher, true);
    window.removeEventListener("pointercancel", this._relacher, true);
    clearInterval(this._minuteur);
  }

  /**
   * Relit seulement l'état vivant (décisions, présence, Tempo, journal), sans
   * toucher à la configuration en cours de modification. Pas de redessin pendant
   * une saisie, pour ne pas faire perdre le curseur.
   */
  async _rafraichirEtat() {
    if (!this._hass || !this._config) return;
    try {
      const reponse = await this._hass.callWS({ type: "chauffage_sur_mesure/lire" });
      this._etat = { ...reponse, lu_a: new Date() };
    } catch (_erreur) {
      return; // nouvelle tentative au prochain passage
    }
    const actif = this.shadowRoot.activeElement;
    if (actif && ["INPUT", "SELECT"].includes(actif.tagName)) return;
    this._rendreSiLibre();
  }

  /** Redessine, sauf pendant un clic (reporté au relâchement du bouton de la souris). */
  _rendreSiLibre() {
    if (this._pointeurEnfonce) { this._rendreEnAttente = true; return; }
    this._rendreEnAttente = false;
    this._rendre();
  }

  /** Home Assistant fournit l'objet hass ; le premier passage déclenche le chargement. */
  set hass(hass) {
    const premier = !this._hass;
    const avant = this._hass;
    this._hass = hass;
    if (premier) { this._charger(); return; }
    // 0.21.0 : langue changée dans le profil Home Assistant → nouveau catalogue, nouveau rendu
    if (this._config && langueDe(hass).locale !== TEXTES.locale) chargerLangue(hass, VERSION_PANNEAU).then(() => this._rendreSiLibre());
    // Une entité de l'intégration a changé (mode, décisions, présence…) : on relit l'état
    // tout de suite (au plus une fois toutes les 0,5 s) au lieu d'attendre les 20 s.
    const lesNotres = (e) => e.startsWith("sensor.chauffage_sur_mesure_") || e.startsWith("select.chauffage_sur_mesure_") || e.startsWith("switch.chauffage_sur_mesure_");
    if (avant && Object.keys(hass.states).some((e) => lesNotres(e) && avant.states[e] !== hass.states[e])) {
      clearTimeout(this._relectureProche);
      this._relectureProche = setTimeout(() => this._rafraichirEtat(), 500);
    }
    // Onglet Présence et modes : l'état affiché des interrupteurs suit Home Assistant en direct
    // (sans redessiner pendant une saisie, pour ne pas faire perdre le curseur).
    if (this._onglet === "presence" && this._config) {
      const change = this._config.reglages.interrupteurs.some((i) => avant?.states[i.entity_id] !== hass.states[i.entity_id]);
      const actif = this.shadowRoot.activeElement;
      if (change && !(actif && ["INPUT", "SELECT"].includes(actif.tagName))) this._rendreSiLibre();
    }
  }

  /**
   * Description du panneau fournie par Home Assistant : sa configuration porte
   * la version installée, pour détecter un panneau resté en cache dans le navigateur.
   */
  set panel(valeur) {
    this._versionInstallee = valeur?.config?.version || null;
    // 0.20.3 : rechargement automatique, sauf si des modifications ne sont pas enregistrées
    rechargerSiPerime(this._versionInstallee, VERSION_PANNEAU, !this._modifie);
  }

  /** Propriétés fournies par Home Assistant, non utilisées. */
  set narrow(_valeur) {}
  set route(_valeur) {}

  // ----- Données ------------------------------------------------------------------

  /** Lit la configuration et l'état depuis Home Assistant. */
  async _charger() {
    await chargerLangue(this._hass, VERSION_PANNEAU); // 0.21.0 : langue de l'utilisateur
    try {
      const reponse = await this._hass.callWS({ type: "chauffage_sur_mesure/lire" });
      this._etat = { ...reponse, lu_a: new Date() };
      completerConfiguration(reponse.configuration);
      this._original = JSON.stringify(reponse.configuration);
      if (BROUILLON && BROUILLON.original === this._original) {
        // Retour sur le panneau : on retrouve les modifications non enregistrées.
        this._config = structuredClone(BROUILLON.config);
        this._message = { type: "info", texte: tr("Vos modifications non enregistrées ont été retrouvées.") };
      } else {
        // On ne signale une perte que si le brouillon contenait vraiment autre chose.
        if (BROUILLON && JSON.stringify(completerConfiguration(structuredClone(BROUILLON.config))) !== this._original) {
          this._message = { type: "erreur", texte: tr("Des modifications non enregistrées ont été abandonnées : la configuration a été changée ailleurs entre-temps.") };
        }
        BROUILLON = null;
        this._config = structuredClone(reponse.configuration);
      }
      this._erreurChargement = null;
      this._selectionsParDefaut();
    } catch (erreur) {
      this._erreurChargement = erreur.message || String(erreur);
    }
    this._rendre();
  }

  /** Choisit un élément sélectionné par défaut dans chaque onglet. */
  _selectionsParDefaut() {
    const c = this._config;
    const existe = (liste, id) => liste.some((x) => (x.id ?? x.entity_id) === id);
    if (!existe(c.plannings, this._sel.planning)) this._sel.planning = c.plannings[0]?.id ?? null;
    if (!existe(c.programmes, this._sel.programme)) this._sel.programme = c.programmes[0]?.id ?? null;
    if (!existe(c.modeles, this._sel.modele)) this._sel.modele = c.modeles[0]?.id ?? null;
    if (!existe(c.chauffages, this._sel.chauffage)) this._sel.chauffage = c.chauffages[0]?.entity_id ?? null;
    const planning = this._planning();
    if (planning && !planning.jours.includes(this._sel.jour)) this._sel.jour = planning.jours[0] ?? 0;
  }

  /** Vrai si la configuration en mémoire diffère de celle enregistrée. */
  get _modifie() {
    return this._config && JSON.stringify(this._config) !== this._original;
  }

  /** Droits de l'utilisateur du panneau (0.19.0), donnés par « lire ». */
  get _droits() {
    return this._etat?.droits || { profil: "administrateur", nom: "Administrateur", carte: true, modes: true,
      couts: true, panneau: true, plannings: true, reglages: true };
  }

  /** L'onglet (par défaut l'onglet affiché) peut-il être modifié avec ce profil ? */
  _ongletModifiable(onglet = this._onglet) {
    const d = this._droits;
    return d.reglages || (d.plannings && ONGLETS_PLANNINGS.includes(onglet));
  }

  /** L'action d'un bouton est-elle permise avec ce profil ? */
  _actionPermise(action) {
    if (ACTIONS_LIBRES.has(action)) return true;
    if (ACTIONS_MODES.has(action)) return !!this._droits.modes;
    return this._ongletModifiable();
  }

  /** Grise les champs et les boutons que le profil ne permet pas d'utiliser (onglet en lecture seule). */
  _verrouiller() {
    if (!this._config || this._ongletModifiable()) return;
    const page = this.shadowRoot.querySelector(".page");
    if (!page) return;
    page.querySelectorAll("[data-champ]").forEach((el) => {
      if (el.dataset.champ !== "analyse" && el.dataset.champ !== "simulation") { el.disabled = true; el.setAttribute("aria-disabled", "true"); }
    });
    page.querySelectorAll("[data-action]").forEach((el) => {
      if (this._actionPermise(el.dataset.action)) return;
      el.disabled = true;
      el.setAttribute("aria-disabled", "true");
      el.classList.add("verrouille");
    });
    page.querySelectorAll("[draggable]").forEach((el) => { el.draggable = false; });
  }

  /** Liste de toutes les erreurs bloquantes avant enregistrement. */
  _erreursGlobales() {
    const erreurs = [];
    for (const p of this._config.plannings) {
      if (!p.nom.trim()) erreurs.push(tr("Un planning n'a pas de nom."));
      for (const j of p.jours) {
        if (erreursPlages(p.plages[j] || []).some(Boolean)) erreurs.push(tr("{planning}, {jour} : plages à corriger.", { planning: p.nom, jour: JOURS[j] }));
      }
    }
    return erreurs;
  }

  /** Envoie la configuration à Home Assistant. */
  async _enregistrer() {
    if (this._erreursGlobales().length) return;
    this._enCours = true;
    this._rendre();
    try {
      const reponse = await this._hass.callWS({ type: "chauffage_sur_mesure/enregistrer", configuration: this._config });
      // Enregistré : la configuration en mémoire devient la référence tout de suite.
      // Sans cela, un rafraîchissement pendant l'attente ci-dessous recréait un
      // brouillon périmé, signalé à tort comme « abandonné » au rechargement.
      this._original = JSON.stringify(this._config);
      BROUILLON = null;
      DERNIER_ENREGISTREMENT = new Date();
      this._message = { type: "ok", texte: reponse?.partiel
        ? tr("Plannings, saisons et modèles enregistrés et appliqués aux chauffages.")
        : tr("Configuration enregistrée et appliquée aux chauffages.") };
      // Si la liste des chauffages a changé, l'intégration se recharge : on attend un peu.
      await new Promise((r) => setTimeout(r, 1500));
      await this._charger();
    } catch (erreur) {
      this._message = { type: "erreur", texte: erreur.message || String(erreur) };
    }
    this._enCours = false;
    this._rendre();
  }

  /** Élément sélectionné dans chaque onglet (planning, programme, modèle, chauffage). */
  _planning() { return this._config.plannings.find((p) => p.id === this._sel.planning); }
  _programme() { return this._config.programmes.find((p) => p.id === this._sel.programme); }
  _modele() { return this._config.modeles.find((m) => m.id === this._sel.modele); }
  _chauffage() { return this._config.chauffages.find((c) => c.entity_id === this._sel.chauffage); }

  /** Nom à afficher pour un chauffage : nom local, sinon nom Home Assistant. */
  _nomChauffage(c) {
    return c.nom || this._hass.states[c.entity_id]?.attributes.friendly_name || c.entity_id;
  }

  /** Pièce Home Assistant d'une entité (la sienne, sinon celle de son appareil) ; "" si aucune. */
  _piece(entityId) {
    const entite = this._hass.entities?.[entityId];
    const zone = entite?.area_id || this._hass.devices?.[entite?.device_id]?.area_id;
    return (zone && this._hass.areas?.[zone]?.name) || "";
  }

  // ----- Événements ---------------------------------------------------------------

  /** Clics sur les boutons (attribut data-action). */
  // Ordre de la cascade solaire ------------------------------------------------------------

  /** Équipements participant à la cascade, dans l'ordre de leurs rangs (clé « type|entity_id »). */
  _ordreCascade() {
    const c = this._config;
    return [
      ...c.chauffages.map((x) => ({ cle: `chauffage|${x.entity_id}`, objet: x })),
      ...c.relais.map((x) => ({ cle: `relais|${x.entity_id}`, objet: x })),
    ].filter((e) => e.objet.solaire.participe).sort((a, b) => a.objet.solaire.rang - b.objet.solaire.rang);
  }

  /** Renumérote les rangs 1, 2, 3… dans l'ordre donné (liste de clés « type|entity_id »). */
  _appliquerOrdre(cles) {
    const parCle = Object.fromEntries(this._ordreCascade().map((e) => [e.cle, e.objet]));
    cles.forEach((cle, i) => { if (parCle[cle]) parCle[cle].solaire.rang = i + 1; });
  }

  /** Déplace un équipement d'un cran vers le haut (-1) ou le bas (+1). */
  _deplacerCascade(cle, sens) {
    const cles = this._ordreCascade().map((e) => e.cle);
    const i = cles.indexOf(cle);
    const j = i + sens;
    if (i < 0 || j < 0 || j >= cles.length) return;
    [cles[i], cles[j]] = [cles[j], cles[i]];
    this._appliquerOrdre(cles);
  }

  /** Début du glisser d'une ligne de la cascade. */
  _surGlisser(e) {
    const ligne = e.target.closest?.("[data-glisser]");
    if (!ligne || !this._ongletModifiable()) return;
    this._glisse = ligne.dataset.glisser;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", this._glisse);
    ligne.classList.add("glisse");
  }

  /** Survol d'une ligne : indique où l'équipement sera déposé (au-dessus ou au-dessous). */
  _surSurvol(e) {
    const ligne = e.target.closest?.("[data-glisser]");
    if (!this._glisse || !ligne) return;
    e.preventDefault();
    const zone = ligne.getBoundingClientRect();
    const dessous = e.clientY > zone.top + zone.height / 2;
    this.shadowRoot.querySelectorAll(".depot-avant, .depot-apres").forEach((x) => x.classList.remove("depot-avant", "depot-apres"));
    ligne.classList.add(dessous ? "depot-apres" : "depot-avant");
  }

  /** Dépôt : l'équipement prend sa nouvelle place et tous les rangs sont renumérotés. */
  _surDepot(e) {
    const ligne = e.target.closest?.("[data-glisser]");
    if (!this._glisse || !ligne) return;
    e.preventDefault();
    const cles = this._ordreCascade().map((x) => x.cle).filter((cle) => cle !== this._glisse);
    let position = cles.indexOf(ligne.dataset.glisser);
    if (position < 0) position = cles.length;
    else if (ligne.classList.contains("depot-apres")) position += 1;
    cles.splice(position, 0, this._glisse);
    this._appliquerOrdre(cles);
    this._finGlisser();
    this._rendre();
  }

  /** Fin du glisser (déposé ou annulé). */
  _finGlisser() {
    this._glisse = null;
    this.shadowRoot.querySelectorAll(".glisse, .depot-avant, .depot-apres").forEach((x) => x.classList.remove("glisse", "depot-avant", "depot-apres"));
  }

  _surClic(evenement) {
    const cible = evenement.target.closest("[data-action]");
    if (!cible || cible.tagName === "SELECT" || cible.tagName === "INPUT") return;
    const { action } = cible.dataset;
    if (this._occupe.has(action)) return; // calcul en cours : le clic est ignoré
    if (!this._actionPermise(action)) return; // 0.19.0 : profil sans ce droit
    if (action === "ouvrir-entite") { // 0.19.1 : fiche de l'entité (fenêtre « plus d'infos » de HA)
      this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: cible.dataset.entite }, bubbles: true, composed: true }));
      return;
    }
    const c = this._config;
    const valeur = cible.dataset.valeur;
    const index = Number(cible.dataset.index);

    switch (action) {
      case "onglet": this._onglet = valeur; this._message = null; break;
      case "energie-vue": this._energieVue = valeur; break;
      case "solaire-vue": this._solaireVue = valeur; break;
      case "enregistrer": this._enregistrer(); return;
      case "annuler":
        if (!confirm(tr("Abandonner toutes les modifications non enregistrées ?"))) return;
        this._config = JSON.parse(this._original);
        this._selectionsParDefaut();
        this._message = { type: "info", texte: tr("Modifications abandonnées.") };
        break;
      case "recharger": this._charger(); return;
      case "ajouter-aux": c.bilan.auxiliaires.push({ entite: "", chauffage: "" }); break;
      case "retirer-aux": c.bilan.auxiliaires.splice(index, 1); break;
      case "ajouter-piece": {
        const ids = c.bilan.pieces.map((p) => p.id);
        let n = c.bilan.pieces.length + 1;
        while (ids.includes(`piece_${n}`)) n += 1;
        c.bilan.pieces.push({ id: `piece_${n}`, nom: tr("Pièce {n}", { n }), surface_m2: 0, temperature: "", chauffages: [] });
        break;
      }
      case "retirer-piece": c.bilan.pieces.splice(index, 1); break;
      case "proposer-pieces": {
        if (c.bilan.pieces.length && !confirm(tr("Remplacer les pièces actuelles par celles des zones de Home Assistant ?"))) return;
        c.bilan.pieces = proposerPieces(this._etat?.zones || {}, c.bilan.pieces);
        break;
      }
      case "analyse-periode": {
        this._analyse.periode = valeur;
        this._simulation.resultat = null;
        if (valeur !== "perso") this._lancerAnalyse();
        break;
      }
      case "analyser": this._lancerAnalyse(); return;
      case "simuler": this._lancerSimulation(); return;
      case "analyse-evenement": {
        const ev = this._analyse.resultat?.evenements?.[index];
        if (!ev) return;
        if (this._analyse.evenement?.ev === ev) { this._analyse.evenement = null; break; }
        this._enAttente("analyse-evenement", async () => {
          try {
            const serie = await this._hass.callWS({ type: "chauffage_sur_mesure/analyse_evenement", evenement: ev });
            this._analyse.evenement = { ev, serie };
          } catch (e) {
            this._message = { type: "erreur", texte: tr("Graphique impossible : {erreur}", { erreur: e?.message || e }) };
          }
        });
        return;
      }
      case "forcer-relais":
      case "arreter-forcage": {
        const id = cible.dataset.id;
        const relais = c.relais.find((x) => x.entity_id === id);
        this._enAttente(action, async () => {
          try {
            const r = await this._hass.callWS({ type: "chauffage_sur_mesure/forcer", entity_id: id,
              arreter: action === "arreter-forcage", duree: action === "forcer-relais" ? relais?.forcage_min ?? 60 : undefined });
            if (this._etat) this._etat.forcages = r.forcages;
          } catch (e) {
            this._message = { type: "erreur", texte: tr("Forçage impossible : {erreur}", { erreur: e?.message || e }) };
          }
        });
        return;
      }
      case "exporter-enregistreur": this._enAttente("exporter-enregistreur", () => this._exporterEnregistreur()); return;

      // Plannings
      case "choisir-planning": this._sel.planning = valeur; this._selectionsParDefaut(); break;
      case "nouveau-planning": {
        const id = nouvelId("planning", c.plannings.map((p) => p.id));
        c.plannings.push({ id, nom: "Nouveau planning", jours: [0, 1, 2, 3, 4], plages: Object.fromEntries([0, 1, 2, 3, 4].map((j) => [j, [{ debut: 0, temperature: 19 }]])) });
        this._sel.planning = id; this._sel.jour = 0;
        break;
      }
      case "dupliquer-planning": {
        const p = this._planning();
        const copie = structuredClone(p);
        copie.nom = tr("{nom} (copie)", { nom: p.nom });
        copie.id = nouvelId(copie.nom, c.plannings.map((x) => x.id));
        c.plannings.push(copie);
        this._sel.planning = copie.id;
        break;
      }
      case "supprimer-planning": {
        const p = this._planning();
        const utilisateurs = c.programmes.filter((pr) => Object.values(pr.jours).includes(p.id)).map((pr) => pr.nom);
        if (utilisateurs.length) {
          this._message = { type: "erreur", texte: tr("« {nom} » est utilisé par : {liste}. Retirez-le d'abord de ces programmes.", { nom: p.nom, liste: utilisateurs.join(", ") }) };
        } else if (confirm(tr("Supprimer le planning « {nom} » ?", { nom: p.nom }))) {
          c.plannings = c.plannings.filter((x) => x.id !== p.id);
          this._selectionsParDefaut();
        }
        break;
      }
      case "basculer-jour": {
        const p = this._planning();
        const jour = Number(valeur);
        if (p.jours.includes(jour)) {
          p.jours = p.jours.filter((j) => j !== jour);
        } else {
          p.jours = [...p.jours, jour].sort();
          if (!p.plages[jour]?.length) {
            const modele = p.jours.find((j) => p.plages[j]?.length);
            p.plages[jour] = modele !== undefined ? structuredClone(p.plages[modele]) : [{ debut: 0, temperature: 19 }];
          }
        }
        this._selectionsParDefaut();
        break;
      }
      case "choisir-jour": this._sel.jour = Number(valeur); break;
      case "ajouter-plage": {
        const plages = this._planning().plages[this._sel.jour];
        const derniere = plages[plages.length - 1];
        plages.push({ debut: Math.min(derniere.debut + 60, 1438), temperature: derniere.temperature });
        break;
      }
      case "supprimer-plage": this._planning().plages[this._sel.jour].splice(index, 1); break;
      case "copier-jour": {
        const p = this._planning();
        for (const j of p.jours) if (j !== this._sel.jour) p.plages[j] = structuredClone(p.plages[this._sel.jour]);
        this._message = { type: "ok", texte: tr("Plages de {jour} copiées vers les autres jours du planning.", { jour: JOURS[this._sel.jour] }) };
        break;
      }

      // Programmes saisonniers
      case "choisir-programme": this._sel.programme = valeur; break;
      case "nouveau-programme": {
        const id = nouvelId("programme", c.programmes.map((p) => p.id));
        c.programmes.push({ id, nom: "Nouveau programme", saison: "winter", jours: {} });
        this._sel.programme = id;
        break;
      }
      case "dupliquer-programme": {
        const copie = structuredClone(this._programme());
        copie.nom = tr("{nom} (copie)", { nom: copie.nom });
        copie.id = nouvelId(copie.nom, c.programmes.map((x) => x.id));
        c.programmes.push(copie);
        this._sel.programme = copie.id;
        break;
      }
      case "supprimer-programme": {
        const p = this._programme();
        const utilisateurs = c.modeles.filter((m) => Object.values(m.programmes).includes(p.id)).map((m) => m.nom);
        if (utilisateurs.length) {
          this._message = { type: "erreur", texte: tr("« {nom} » est utilisé par les modèles : {liste}.", { nom: p.nom, liste: utilisateurs.join(", ") }) };
        } else if (confirm(tr("Supprimer le programme « {nom} » ?", { nom: p.nom }))) {
          c.programmes = c.programmes.filter((x) => x.id !== p.id);
          this._selectionsParDefaut();
        }
        break;
      }

      // Modèles
      case "choisir-modele": this._sel.modele = valeur; break;
      case "nouveau-modele": {
        const id = nouvelId("modele", c.modeles.map((m) => m.id));
        c.modeles.push({ id, nom: tr("Nouveau modèle"), programmes: {}, modes_hvac: { winter: "heat", spring: "heat", autumn: "heat", summer: "off" } });
        this._sel.modele = id;
        break;
      }
      case "dupliquer-modele": {
        const copie = structuredClone(this._modele());
        copie.nom = tr("{nom} (copie)", { nom: copie.nom });
        copie.id = nouvelId(copie.nom, c.modeles.map((x) => x.id));
        c.modeles.push(copie);
        this._sel.modele = copie.id;
        break;
      }
      case "supprimer-modele": {
        const m = this._modele();
        const utilisateurs = c.chauffages.filter((ch) => ch.modele_id === m.id).map((ch) => this._nomChauffage(ch));
        if (utilisateurs.length) {
          this._message = { type: "erreur", texte: tr("« {nom} » est affecté à : {liste}.", { nom: m.nom, liste: utilisateurs.join(", ") }) };
        } else if (confirm(tr("Supprimer le modèle « {nom} » ?", { nom: m.nom }))) {
          c.modeles = c.modeles.filter((x) => x.id !== m.id);
          this._selectionsParDefaut();
        }
        break;
      }

      // Présence et modes
      case "ajouter-personne": {
        const choix = this.shadowRoot.querySelector("#nouvelle-personne")?.value;
        if (choix) {
          // Un capteur de distance seul sert à la fois d'identifiant et de mesure.
          const capteur = choix.startsWith("person.") ? null : choix;
          c.reglages.personnes.push({ entity_id: choix, nom: null, capteur_distance: capteur, rayon_km: 19,
            anticipation: false, seuil_anticipation_km: null, heures_retour: {}, preferer_manuel: false });
        }
        break;
      }
      case "retirer-personne": c.reglages.personnes.splice(index, 1); break;
      case "ajouter-interrupteur": {
        const choix = this.shadowRoot.querySelector("#nouvel-interrupteur")?.value;
        if (choix) c.reglages.interrupteurs.push({ entity_id: choix, actions: {} });
        break;
      }
      case "retirer-interrupteur": c.reglages.interrupteurs.splice(index, 1); break;
      case "ajouter-action": {
        const inter = c.reglages.interrupteurs[index];
        // Première valeur connue de l'interrupteur pas encore utilisée ; à défaut, saisie libre.
        let cle = valeursInterrupteur(this._hass, inter.entity_id).find((v) => !(v in inter.actions));
        if (!cle) {
          cle = tr("valeur à saisir");
          for (let n = 2; cle in inter.actions; n += 1) cle = tr("valeur à saisir {n}", { n });
        }
        inter.actions[cle] = "present_force";
        break;
      }
      case "retirer-action": delete c.reglages.interrupteurs[index].actions[cible.dataset.cle]; break;

      // Ouvertures
      case "ajouter-ouverture": {
        const ch = c.chauffages.find((x) => x.entity_id === valeur);
        const choix = this.shadowRoot.querySelector(`#ouv-${index}`)?.value;
        if (ch && choix && !ch.ouvertures.includes(choix)) ch.ouvertures.push(choix);
        break;
      }
      case "retirer-ouverture": {
        const ch = c.chauffages.find((x) => x.entity_id === valeur);
        ch.ouvertures = ch.ouvertures.filter((e) => e !== cible.dataset.cle);
        break;
      }

      // Surplus solaire
      case "ajouter-relais": {
        const choix = this.shadowRoot.querySelector("#nouveau-relais")?.value;
        if (choix && !c.relais.some((x) => x.entity_id === choix)) {
          const select = choix.startsWith("select.") || choix.startsWith("input_select.");
          const options = this._hass.states[choix]?.attributes.options || [];
          c.relais.push({ entity_id: choix, nom: null, valeur_marche: select ? options[0] ?? "" : "on",
            valeur_arret: select ? options[options.length - 1] ?? "" : "off",
            solaire: { ...participationDefaut(true), rang: this._ordreCascade().length + 1 }, quotidien: quotidienDefaut() });
        }
        break;
      }
      case "retirer-relais": c.relais = c.relais.filter((x) => x.entity_id !== valeur); break;
      // Énergie : stocks, livraisons, consommateurs
      case "ajouter-periode-vacances":
        c.vacances.periodes.push({ nom: "Vacances", debut: "", fin: "" });
        break;
      case "retirer-periode-vacances":
        c.vacances.periodes.splice(Number(valeur), 1);
        break;
      case "ajouter-stock": {
        const id = nouvelId(ENERGIES_STOCK[valeur].nom, c.stocks.map((x) => x.id));
        c.stocks.push(stockDefaut(valeur, id));
        break;
      }
      case "supprimer-stock":
        if (confirm(tr("Supprimer ce stock et son suivi ?"))) c.stocks = c.stocks.filter((x) => x.id !== valeur);
        break;
      case "ajouter-livraison":
        c.stocks.find((x) => x.id === valeur).livraisons.push({ date: new Date().toISOString().slice(0, 10), quantite: 0, prix_total: 0 });
        break;
      case "ajouter-inventaire":
        c.stocks.find((x) => x.id === valeur).inventaires.push({ date: new Date().toISOString().slice(0, 10), quantite: 0 });
        break;
      case "retirer-inventaire": {
        const [id, i] = valeur.split("|");
        c.stocks.find((x) => x.id === id).inventaires.splice(Number(i), 1);
        break;
      }
      case "retirer-livraison": {
        const [id, i] = valeur.split("|");
        c.stocks.find((x) => x.id === id).livraisons.splice(Number(i), 1);
        break;
      }
      case "ajouter-consommateur": {
        const st = c.stocks.find((x) => x.id === valeur);
        const choix = this.shadowRoot.querySelector(`#nouveau-conso-${CSS.escape(valeur)}`)?.value;
        if (choix && !st.consommateurs.some((x) => x.entity_id === choix)) {
          st.consommateurs.push(consommateurDefaut(choix, st.energie, this._hass.states[choix]?.state ?? null));
        }
        break;
      }
      case "ajouter-etat-conso": {
        const [id, i] = valeur.split("|");
        const conso = c.stocks.find((x) => x.id === id).consommateurs[Number(i)];
        conso.etats = { ...(conso.etats || {}), [tr("état {n}", { n: Object.keys(conso.etats || {}).length + 1 })]: 0 };
        break;
      }
      case "retirer-etat-conso": {
        const [id, i, j] = valeur.split("|");
        const conso = c.stocks.find((x) => x.id === id).consommateurs[Number(i)];
        conso.etats = Object.fromEntries(Object.entries(conso.etats).filter((_, k) => k !== Number(j)));
        break;
      }
      case "retirer-consommateur": {
        const [id, i] = valeur.split("|");
        c.stocks.find((x) => x.id === id).consommateurs.splice(Number(i), 1);
        break;
      }
      case "importer-pellets": this._importerPellets(); break;
      case "monter-cascade": this._deplacerCascade(valeur, -1); break;
      case "descendre-cascade": this._deplacerCascade(valeur, 1); break;

      // Chauffages
      case "choisir-chauffage": this._sel.chauffage = valeur; break;
      case "ajouter-chauffage": {
        const choix = this.shadowRoot.querySelector("#nouveau-chauffage")?.value;
        if (choix) {
          c.chauffages.push(completerChauffage({ entity_id: choix, nom: null, modele_id: c.modeles[0]?.id ?? null, exclu: false, zone_active: true, action_arret: "off", temperature_hors_gel: 7, consigne_min: null, consigne_max: null, invite: false, consigne_invite: null }));
          this._sel.chauffage = choix;
        }
        break;
      }
      case "retirer-chauffage": {
        const ch = this._chauffage();
        if (confirm(tr("Retirer « {nom} » de la gestion ? Le thermostat ne sera plus piloté.", { nom: this._nomChauffage(ch) }))) {
          c.chauffages = c.chauffages.filter((x) => x.entity_id !== ch.entity_id);
          this._selectionsParDefaut();
        }
        break;
      }
      default: return;
    }
    this._rendre();
  }

  /** Changements des champs (attribut data-champ). */
  _surChangement(evenement) {
    // Filtre du journal : simple affichage, ne modifie pas la configuration.
    if (evenement.target.id === "filtre-journal") {
      this._filtreJournal = evenement.target.value;
      this._rendre();
      return;
    }
    const champ = evenement.target.closest("[data-champ]");
    if (!champ) return;
    const nom = champ.dataset.champ;
    if (nom !== "analyse" && !this._ongletModifiable()) { this._rendre(); return; } // 0.19.0 : lecture seule
    const index = Number(champ.dataset.index);
    const valeur = champ.type === "checkbox" ? champ.checked : champ.value;
    const nombre = (v) => (v === "" || v === null ? null : Number(String(v).replace(",", ".")));
    const c = this._config;

    switch (nom) {
      case "droits-defaut": c.droits.defaut = valeur; break;
      case "droit-utilisateur": {
        if (valeur) c.droits.utilisateurs[champ.dataset.cle] = valeur; else delete c.droits.utilisateurs[champ.dataset.cle];
        break;
      }
      case "planning-nom": this._planning().nom = valeur; break;
      case "plage-heure": {
        const minutes = depuisHeure(valeur);
        if (minutes !== null) this._planning().plages[this._sel.jour][index].debut = minutes;
        break;
      }
      case "plage-temperature": this._planning().plages[this._sel.jour][index].temperature = nombre(valeur) ?? 19; break;
      case "plage-arret": {
        // Plage d'arrêt (0.16.7) : la température est gardée pour le jour où l'arrêt est décoché
        const plage = this._planning().plages[this._sel.jour][index];
        if (valeur) plage.arret = true; else delete plage.arret;
        break;
      }
      case "programme-nom": this._programme().nom = valeur; break;
      case "programme-saison": this._programme().saison = valeur; break;
      case "programme-jour": {
        const p = this._programme();
        if (valeur) p.jours[champ.dataset.jour] = valeur; else delete p.jours[champ.dataset.jour];
        break;
      }
      case "modele-nom": this._modele().nom = valeur; break;
      case "modele-programme": {
        const m = this._modele();
        if (valeur) m.programmes[champ.dataset.saison] = valeur; else delete m.programmes[champ.dataset.saison];
        break;
      }
      case "modele-hvac": this._modele().modes_hvac[champ.dataset.saison] = valeur; break;
      case "chauffage": {
        const ch = this._chauffage();
        const cle = champ.dataset.cle;
        if (["consigne_min", "consigne_max", "consigne_invite", "temperature_hors_gel"].includes(cle)) ch[cle] = nombre(valeur);
        else if (["duree_demarrage", "duree_arret", "marche_min", "arret_min", "preavance_min"].includes(cle)) ch[cle] = Math.max(0, nombre(valeur) ?? 0);
        else if (cle === "nom") ch.nom = valeur.trim() || null;
        else if (cle === "modele_id") ch.modele_id = valeur || null;
        else if (cle === "tempo_secours") ch.tempo_secours = valeur === "oui" ? true : valeur === "non" ? false : null;
        else ch[cle] = valeur;
        break;
      }
      case "tempo": {
        const ch = completerChauffage(this._chauffage());
        ch.tempo_grille[champ.dataset.couleur][champ.dataset.periode] = valeur;
        break;
      }
      case "temp-ext": {
        const ch = completerChauffage(this._chauffage());
        const saison = champ.dataset.saison;
        const critere = (ch.temp_ext[saison] ??= { critere: "aucun", seuil: null, seuil2: null });
        if (champ.dataset.cle === "critere") critere.critere = valeur;
        else critere[champ.dataset.cle] = nombre(valeur);
        break;
      }
      case "personne": {
        const personne = c.reglages.personnes[index];
        const cle = champ.dataset.cle;
        if (cle === "rayon_km") { if (nombre(valeur) !== null) personne.rayon_km = nombre(valeur); }
        else if (cle === "seuil_anticipation_km") personne.seuil_anticipation_km = nombre(valeur);
        else if (["anticipation", "preferer_manuel"].includes(cle)) personne[cle] = valeur;
        else personne[cle] = valeur.trim() || null;
        break;
      }
      case "personne-heure": {
        const minutes = depuisHeure(valeur);
        const heures = c.reglages.personnes[index].heures_retour;
        if (minutes === null) delete heures[champ.dataset.jour]; else heures[champ.dataset.jour] = minutes;
        break;
      }
      case "anticip-reglage": if (nombre(valeur) !== null) c.reglages.anticipation[champ.dataset.cle] = nombre(valeur); break;
      case "ouv-reglage": {
        const cle = champ.dataset.cle;
        if (cle === "actif") c.reglages.ouvertures.actif = valeur;
        else if (cle === "action") c.reglages.ouvertures.action = valeur;
        else if (nombre(valeur) !== null) c.reglages.ouvertures[cle] = nombre(valeur);
        break;
      }
      case "sol-reglage": {
        const cle = champ.dataset.cle;
        const s = c.reglages.solaire;
        if (typeof s[cle] === "boolean") s[cle] = valeur;
        else if (typeof s[cle] === "number") { if (nombre(valeur) !== null) s[cle] = nombre(valeur); }
        else s[cle] = valeur;
        break;
      }
      case "sol-part": {
        const liste = champ.dataset.type === "relais" ? c.relais : c.chauffages;
        const cible = liste.find((x) => x.entity_id === champ.dataset.id);
        const cle = champ.dataset.cle;
        if (cle === "participe" && valeur) {
          // Un équipement qui rejoint la cascade se place en dernier.
          cible.solaire.rang = this._ordreCascade().length + 1;
          cible.solaire.participe = true;
          this._appliquerOrdre(this._ordreCascade().map((e) => e.cle));
        } else if (typeof cible.solaire[cle] === "boolean") cible.solaire[cle] = valeur;
        else if (cle === "entite_puissance" || cle === "mode_consigne") cible.solaire[cle] = valeur;
        else if (nombre(valeur) !== null) cible.solaire[cle] = cle === "rang" ? Math.round(nombre(valeur)) : nombre(valeur);
        break;
      }
      case "relais-quotidien": {
        // Réglages du chauffe-eau
        const q = c.relais.find((x) => x.entity_id === champ.dataset.id).quotidien;
        const cle = champ.dataset.cle;
        if (typeof q[cle] === "boolean") q[cle] = valeur;
        else if (["duree_h", "decalage_hc_min", "controle_min", "temperature_max", "hysteresis", "marche_min_min", "arret_min_min"].includes(cle)) {
          q[cle] = Math.max(0, nombre(valeur) ?? 0);
        } else q[cle] = valeur;
        if (cle === "type_chauffe_eau") [q.marche_min_min, q.arret_min_min] = CYCLES_CHAUFFE_EAU[valeur] || [0, 0];
        break;
      }
      case "simulation": {
        this._simulation[champ.dataset.cle] = champ.dataset.cle === "ecart" ? Number(valeur) : valeur;
        this._simulation.resultat = null;
        this._rendre();
        return;
      }
      case "analyse": {
        this._analyse[champ.dataset.cle] = valeur;
        if (["debut", "fin"].includes(champ.dataset.cle)) this._simulation.resultat = null;
        if (champ.dataset.cle === "reference") this._lancerAnalyse();
        this._rendre();
        return;
      }
      case "bilan-piece": {
        const piece = c.bilan.pieces[index];
        const cle = champ.dataset.cle;
        if (cle === "surface_m2") piece.surface_m2 = Math.max(0, nombre(valeur) ?? 0);
        else piece[cle] = valeur;
        break;
      }
      case "bilan-chauffage-piece": {
        const id = champ.dataset.id;
        c.bilan.pieces.forEach((p) => { p.chauffages = p.chauffages.filter((e) => e !== id); });
        const cible = c.bilan.pieces.find((p) => p.id === valeur);
        if (cible) cible.chauffages.push(id);
        c.bilan.pieces.forEach((p) => { if (p.temperature && p.temperature.startsWith("climate.") && !p.chauffages.includes(p.temperature)) p.temperature = ""; });
        break;
      }
      case "bilan": {
        // Bilan : surface, durées ; « surface|entity », « rendement|entity », « pci|energie », « rendement_stock|energie »
        const b = c.bilan;
        const [genre, cle] = (champ.dataset.cle || "").split("|");
        const n = nombre(valeur);
        if (genre === "actif") b.actif = valeur;
        else if (genre === "surface") { if (n > 0) b.surfaces[cle] = n; else delete b.surfaces[cle]; }
        else if (genre === "rendement") { if (n > 0 && n !== 1) b.rendements_chauffages[cle] = n; else delete b.rendements_chauffages[cle]; }
        else if (genre === "pci") b.pci[cle] = Math.max(0, n ?? 0);
        else if (genre === "rendement_stock") b.rendements[cle] = Math.min(100, Math.max(10, n ?? 85)) / 100;
        else if (genre === "entite_conso_maison" || genre === "entite_production") b[genre] = valeur;
        else if (genre === "part_electromenager") b.part_electromenager = Math.min(100, Math.max(0, n ?? 80)) / 100;
        else if (genre === "variation_int_max") b.variation_int_max = Math.min(5, Math.max(0.1, n ?? 0.5));
        else if (genre === "dju_saison") b.dju_saison = Math.min(6000, Math.max(100, n ?? 2300));
        else if (genre === "coef_ep_elec") b.coef_ep_elec = Math.min(5, Math.max(0, n ?? 0));
        else if (genre === "coef_ep_combustible") b.coef_ep_combustible = Math.min(5, Math.max(0.1, n ?? 1));
        else if (genre === "seuil") {
          // « seuil|i » : limite haute de la classe i (A = 0) ; la grille doit rester croissante
          const i = Number(cle);
          if (n > 0) b.seuils_classes[i] = n;
        }
        else if (genre === "zone") {
          // « zone|stock|chauffage » : chauffage alimenté par ce combustible
          const [, stock, ch] = champ.dataset.cle.split("|");
          const liste = new Set(b.zones_combustible[stock] || []);
          if (valeur) liste.add(ch); else liste.delete(ch);
          b.zones_combustible[stock] = [...liste];
        } else if (genre === "demande") { if (valeur) b.demandes[cle] = valeur; else delete b.demandes[cle]; }
        else if (genre === "aux") {
          // « aux|index|champ »
          const [, i, nomChamp] = champ.dataset.cle.split("|");
          b.auxiliaires[Number(i)][nomChamp] = valeur;
        } else b[genre] = Math.max(0, n ?? 0);
        break;
      }
      case "enregistreur":
        c.enregistreur_jours = Math.min(60, Math.max(0, Math.round(nombre(valeur) ?? 14)));
        break;
      case "prevision":
      case "prevision_courte":
      case "vacances": {
        // Réglages de la prévision solaire ou du mode vacances
        const cible = c[champ.dataset.champ];
        const cle = champ.dataset.cle;
        if (typeof cible[cle] === "boolean") cible[cle] = valeur;
        else if (typeof cible[cle] === "number") cible[cle] = Math.max(0, nombre(valeur) ?? 0);
        else cible[cle] = valeur;
        break;
      }
      case "vacances-periode":
        c.vacances.periodes[index][champ.dataset.cle] = valeur;
        break;
      case "elec-appareil": {
        // Chauffage électrique dont le coût est compté : coche, puissance, capteur
        const e = c.electricite;
        const id = champ.dataset.id;
        let a = e.appareils.find((x) => x.entity_id === id);
        const cle = champ.dataset.cle;
        if (cle === "compter") {
          if (valeur && !a) {
            const ch = c.chauffages.find((x) => x.entity_id === id);
            e.appareils.push({ entity_id: id, puissance_w: ch?.solaire?.puissance_w || 1000, entite_puissance: "" });
          } else if (!valeur) e.appareils = e.appareils.filter((x) => x.entity_id !== id);
        } else if (a) a[cle] = cle === "puissance_w" ? Math.max(0, nombre(valeur) ?? 0) : valeur;
        break;
      }
      case "electricite": {
        // Prix du kWh : data-couleur + data-periode pour la grille Tempo
        const e = c.electricite;
        if (champ.dataset.couleur) e.tarifs[champ.dataset.couleur][champ.dataset.periode] = Math.max(0, nombre(valeur) ?? 0);
        else if (["entite_prix", "entite_reseau", "entite_batterie", "entite_pv"].includes(champ.dataset.cle)) e[champ.dataset.cle] = valeur;
        else if (champ.dataset.cle === "rendement_batterie") e.rendement_batterie = Math.min(100, Math.max(50, nombre(valeur) ?? 85)) / 100;
        else e[champ.dataset.cle] = Math.max(0, nombre(valeur) ?? 0);
        break;
      }
      case "stock": {
        // Réglage d'un stock ; data-cond : valeur saisie en conditionnements (sacs) ou par conditionnement (prix)
        const st = c.stocks.find((x) => x.id === champ.dataset.id);
        const cle = champ.dataset.cle;
        const cond = st.conditionnement_qte > 0 ? st.conditionnement_qte : 1;
        if (["nom", "conditionnement", "date_depart", "fin_saison"].includes(cle)) st[cle] = valeur;
        else if (cle === "energie") {
          st.energie = valeur;
          const e = ENERGIES_STOCK[valeur];
          Object.assign(st, { conditionnement: e.conditionnement, conditionnement_qte: e.qte });
        } else {
          const n = Math.max(0, nombre(valeur) ?? 0);
          if (champ.dataset.cond === "quantite") st[cle] = n * cond;
          else if (champ.dataset.cond === "prix") st[cle] = n / cond;
          else st[cle] = n;
        }
        break;
      }
      case "stock-livraison": {
        const st = c.stocks.find((x) => x.id === champ.dataset.id);
        const l = st.livraisons[index];
        const cle = champ.dataset.cle;
        const cond = st.conditionnement_qte > 0 ? st.conditionnement_qte : 1;
        if (cle === "date") l.date = valeur;
        else if (cle === "quantite") l.quantite = Math.max(0, nombre(valeur) ?? 0) * cond;
        else l[cle] = Math.max(0, nombre(valeur) ?? 0);
        break;
      }
      case "stock-inventaire": {
        const st = c.stocks.find((x) => x.id === champ.dataset.id);
        const inv = st.inventaires[index];
        const cond = st.conditionnement_qte > 0 ? st.conditionnement_qte : 1;
        if (champ.dataset.cle === "date") inv.date = valeur;
        else inv.quantite = Math.max(0, nombre(valeur) ?? 0) * cond;
        break;
      }
      case "stock-conso": {
        const st = c.stocks.find((x) => x.id === champ.dataset.id);
        const conso = st.consommateurs[index];
        const cle = champ.dataset.cle;
        if (cle === "thermostat") {
          // Cases des thermostats d'un appareil commun (déclencheur « thermostats »)
          const t = champ.dataset.thermostat;
          conso.thermostats = valeur ? [...new Set([...(conso.thermostats || []), t])] : (conso.thermostats || []).filter((x) => x !== t);
        } else if (cle === "etat-nom" || cle === "etat-taux") {
          // Lignes « état -> taux par heure » (déclencheur « etat »)
          const lignes = Object.entries(conso.etats || {});
          const i = Number(champ.dataset.ligne);
          if (cle === "etat-nom") lignes[i][0] = valeur.trim();
          else lignes[i][1] = Math.max(0, nombre(valeur) ?? 0);
          conso.etats = Object.fromEntries(lignes.filter(([e]) => e));
        } else if (cle === "declencheur") {
          conso.declencheur = valeur;
          if (valeur === "thermostats" && !conso.thermostats?.length && conso.entity_id.startsWith("climate.")) conso.thermostats = [conso.entity_id];
          if (valeur === "etat" && !Object.keys(conso.etats || {}).length) conso.etats = { chauffe: conso.taux_h };
        } else conso[cle] = ["taux_h", "seuil_w"].includes(cle) ? Math.max(0, nombre(valeur) ?? 0) : valeur;
        break;
      }
      case "chauffe-eau": {
        // Choix de l'interrupteur du chauffe-eau : un seul chauffe-eau à la fois.
        const precedent = c.relais.find((x) => x.quotidien?.chauffe_eau);
        if (precedent?.entity_id === valeur) break;
        const reprise = precedent ? { ...precedent.quotidien } : { ...quotidienDefaut(), duree_h: 2.5 };
        if (precedent) precedent.quotidien = { ...quotidienDefaut() };
        if (!valeur) break;
        let relais = c.relais.find((x) => x.entity_id === valeur);
        if (!relais) {
          relais = { entity_id: valeur, nom: null, valeur_marche: "on", valeur_arret: "off",
            solaire: { ...participationDefaut(true), puissance_w: 2500, rang: this._ordreCascade().length + 1 } };
          c.relais.push(relais);
        }
        relais.quotidien = { ...reprise, chauffe_eau: true };
        break;
      }
      case "relais": {
        const relais = c.relais.find((x) => x.entity_id === champ.dataset.id);
        const cleRelais = champ.dataset.cle;
        relais[cleRelais] = cleRelais === "nom" ? valeur.trim() || null
          : cleRelais === "forcage_min" ? Math.min(720, Math.max(5, nombre(valeur) ?? 60)) : valeur;
        break;
      }
      case "actionneur": {
        const ch = this._chauffage();
        const cle = champ.dataset.cle;
        if (cle === "entity_id") {
          if (!valeur) ch.actionneur = null;
          else {
            const options = this._hass.states[valeur]?.attributes.options;
            ch.actionneur = options
              ? { entity_id: valeur, valeur_marche: options.includes("comfort") ? "comfort" : options[0], valeur_arret: options.includes("frost_protection") ? "frost_protection" : options[options.length - 1], marche: "chauffe" }
              : { entity_id: valeur, valeur_marche: "on", valeur_arret: "off", marche: "chauffe" };
          }
        } else ch.actionneur[cle] = valeur;
        break;
      }
      case "interrupteur-option": {
        const inter = c.reglages.interrupteurs[index];
        const cle = champ.dataset.cle;
        inter[cle] = valeur;
        break;
      }
      case "interrupteur-etat": {
        const actions = c.reglages.interrupteurs[index].actions;
        if (valeur) actions[champ.dataset.valeur] = valeur; else delete actions[champ.dataset.valeur];
        break;
      }
      case "interrupteur-action": {
        const inter = c.reglages.interrupteurs[index];
        const ancienne = champ.dataset.cle;
        if (champ.dataset.role === "mode") { if (valeur) inter.actions[ancienne] = valeur; else delete inter.actions[ancienne]; }
        else if (valeur.trim() && valeur.trim() !== ancienne && !(valeur.trim() in inter.actions)) {
          // Renomme la valeur déclenchante en gardant l'ordre des actions
          inter.actions = Object.fromEntries(Object.entries(inter.actions).map(([k, v]) => [k === ancienne ? valeur.trim() : k, v]));
        }
        break;
      }
      case "reglage-tempo": {
        // 0.20.0 : réglages de la source Tempo
        const t = c.reglages.tempo;
        const cle = champ.dataset.cle;
        if (cle === "prix_auto") t.prix_auto = valeur;
        else if (cle === "offre") { const { nom, ...reglages } = OFFRES_TEMPO[valeur] || {}; Object.assign(t, reglages, { offre: valeur }); }
        else if (["intervalle_min", "reessai_min"].includes(cle)) { if (nombre(valeur) > 0) t[cle] = Math.round(nombre(valeur)); }
        else if (cle === "url") t.url = valeur.trim() || "https://www.api-couleur-tempo.fr/api";
        else if (valeur) t[cle] = valeur;
        break;
      }
      case "reglage": {
        const cle = champ.dataset.cle;
        if (["reimposer_arret", "ignorer_tempo", "tempo_indisponible_vrai", "temp_ext_indisponible_vrai"].includes(cle)) c.reglages[cle] = valeur;
        // Réglages qui désignent une entité (texte, jamais un nombre)
        else if (cle.startsWith("entite_")) c.reglages[cle] = valeur;
        else if (nombre(valeur) === null || Number.isNaN(nombre(valeur))) break; // champ vidé : valeur conservée
        else if (cle === "consigne_absence") c.reglages.consigne_absence[champ.dataset.saison] = nombre(valeur);
        else c.reglages[cle] = nombre(valeur);
        break;
      }
      default: return;
    }
    this._rendre();
  }

  // ----- Affichage ----------------------------------------------------------------

  /** Redessine tout le panneau. */
  _rendre() {
    if (!this._hass) return;
    // Mémorise le brouillon pour le retrouver si l'on quitte le panneau.
    BROUILLON = this._modifie ? { original: this._original, config: structuredClone(this._config) } : null;
    let contenu;
    if (this._erreurChargement && /Droit insuffisant/.test(this._erreurChargement)) {
      // 0.19.0 : panneau visible (un autre utilisateur y a droit) mais pas pour ce profil
      contenu = `<div class="carte"><h2>${tr("Accès non autorisé")}</h2><p class="aide">${esc(this._erreurChargement)}</p></div>`;
    } else if (this._erreurChargement) {
      contenu = `<div class="carte"><h2>${tr("Chargement impossible")}</h2><p class="aide">${esc(this._erreurChargement)}</p>
        <p class="aide">${tr("Vérifiez que l'intégration « Chauffage intelligent sur mesure » est bien ajoutée dans Paramètres → Appareils et services.")}</p>
        <button data-action="recharger">${tr("Réessayer")}</button></div>`;
    } else if (!this._config) {
      contenu = `<p class="aide">${tr("Chargement…")}</p>`;
    } else {
      contenu = this._rendreOnglet();
    }
    // Panneau en cache : le navigateur garde l'ancien code tant que la page n'est pas rechargée.
    const perime = this._versionInstallee && this._versionInstallee !== VERSION_PANNEAU
      ? `<div class="carte alerte">${tr("<strong>Une nouvelle version ({installee}) est installée</strong>, mais votre navigateur affiche encore la {chargee}.", { installee: esc(this._versionInstallee), chargee: VERSION_PANNEAU })}
          ${this._modifie ? tr("Enregistrez vos modifications, puis rechargez la page (Ctrl+F5).") : tr("Rechargez complètement la page (Ctrl+F5) avant de modifier quoi que ce soit.")}</div>` : "";
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <div class="page">${this._rendreEntete()}${perime}${contenu}</div>${this._rendreBarreEnregistrement()}`;
    this._verrouiller();
    this._ajouterRecherches();
    if (this._rubrique) setTimeout(() => this._allerRubrique(), 0);
  }

  /**
   * Zone de recherche au-dessus de chaque liste déroulante longue (12 choix ou plus).
   * Le texte saisi masque les choix qui ne le contiennent pas (nom ou identifiant,
   * sans tenir compte des accents ni des majuscules). Le choix actuel reste toujours
   * visible. Pour les listes « à ajouter », le premier choix trouvé est sélectionné.
   * Le filtre est gardé d'un affichage à l'autre.
   */
  _ajouterRecherches() {
    const normaliser = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    this.shadowRoot.querySelectorAll("select").forEach((liste) => {
      // Liste avec recherche : longues listes, et listes d'entités facultatives (choix « — Aucun — »
      // effaçable par ✕).
      const facultative = [...liste.options].some((o) => o.value === "") && liste.options.length >= 3;
      if ((liste.options.length < SEUIL_RECHERCHE && !facultative) || liste.multiple) return;
      // La liste d'origine reste dans la page (valeur, événement « change ») mais n'est plus affichée.
      liste.classList.add("liste-cachee");
      liste.tabIndex = -1;
      liste.setAttribute("aria-hidden", "true");
      const libelle = liste.getAttribute("aria-label") || liste.closest("label")?.querySelector("span")?.textContent || "Choisir";
      const boite = document.createElement("div");
      boite.className = "liste-recherche";
      boite.innerHTML = `<button type="button" class="liste-bouton" aria-haspopup="listbox" aria-expanded="false"></button>
        <button type="button" class="liste-effacer" hidden>✕</button>
        <div class="liste-panneau" hidden>
          <div class="liste-zone"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
            <input type="search" placeholder="${tr("Rechercher…")}" autocomplete="off"></div>
          <ul role="listbox"></ul>
        </div>`;
      liste.after(boite);
      const bouton = boite.querySelector(".liste-bouton");
      const panneau = boite.querySelector(".liste-panneau");
      const zone = boite.querySelector("input");
      const ul = boite.querySelector("ul");
      zone.setAttribute("aria-label", tr("Rechercher : {libelle}", { libelle }));
      ul.setAttribute("aria-label", libelle);
      bouton.disabled = liste.disabled;
      let actif = 0;
      // Effacer le choix (retour à « — Aucun — ») quand la liste accepte une valeur vide.
      const effacer = boite.querySelector(".liste-effacer");
      const videPermis = [...liste.options].some((o) => o.value === "");
      effacer.setAttribute("aria-label", tr("Effacer : {libelle}", { libelle }));
      effacer.title = tr("Effacer le choix");
      effacer.addEventListener("click", () => choisir(""));
      const majBouton = () => {
        effacer.hidden = !(videPermis && liste.value !== "" && !liste.disabled);
        boite.classList.toggle("effacable", !effacer.hidden);
        const choisie = liste.options[liste.selectedIndex];
        bouton.innerHTML = `<span>${esc(choisie ? choisie.textContent : "—")}</span><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`;
        bouton.setAttribute("aria-label", `${libelle} : ${choisie ? choisie.textContent : "aucun choix"}`);
      };
      const visibles = () => [...ul.querySelectorAll("li")];
      const marquer = () => visibles().forEach((li, i) => {
        li.classList.toggle("survol", i === actif);
        if (i === actif) li.scrollIntoView?.({ block: "nearest" });
      });
      const filtrer = () => {
        const texte = normaliser(zone.value.trim());
        const options = [...liste.options].filter((o) => !texte || normaliser(`${o.textContent} ${o.value}`).includes(texte));
        ul.innerHTML = options.length
          ? options.map((o) => `<li role="option" data-valeur="${esc(o.value)}" aria-selected="${o.selected}" class="${o.selected ? "choisie" : ""}">${esc(o.textContent)}${
              // identifiant affiché seulement pour une entité (« sensor.x »), pas pour une valeur interne (« oui »)
              o.value.includes(".") && !o.textContent.includes(o.value) ? `<small>${esc(o.value)}</small>` : ""}</li>`).join("")
          : `<li class="aucun" aria-disabled="true">${tr("Aucun résultat")}</li>`;
        actif = Math.max(0, options.findIndex((o) => o.selected && texte === ""));
        marquer();
      };
      const fermer = (focus = true) => {
        panneau.hidden = true;
        bouton.setAttribute("aria-expanded", "false");
        if (focus) bouton.focus();
      };
      const ouvrir = () => {
        this.shadowRoot.querySelectorAll(".liste-panneau").forEach((autre) => { autre.hidden = true; });
        panneau.hidden = false;
        bouton.setAttribute("aria-expanded", "true");
        zone.value = "";
        filtrer();
        zone.focus();
      };
      const choisir = (valeur) => {
        if (valeur === undefined) return;
        const avant = liste.value;
        liste.value = valeur;
        fermer();
        majBouton();
        if (avant !== valeur) liste.dispatchEvent(new Event("change", { bubbles: true }));
      };
      bouton.addEventListener("click", () => (panneau.hidden ? ouvrir() : fermer()));
      zone.addEventListener("input", () => { actif = 0; filtrer(); });
      zone.addEventListener("keydown", (e) => {
        const n = visibles().filter((li) => !li.classList.contains("aucun")).length;
        if (e.key === "ArrowDown") { e.preventDefault(); actif = Math.min(n - 1, actif + 1); marquer(); }
        else if (e.key === "ArrowUp") { e.preventDefault(); actif = Math.max(0, actif - 1); marquer(); }
        else if (e.key === "Enter") { e.preventDefault(); choisir(visibles()[actif]?.dataset.valeur); }
        else if (e.key === "Escape") { e.preventDefault(); fermer(); }
      });
      // mousedown : choisi avant que la zone de recherche perde le focus
      ul.addEventListener("mousedown", (e) => {
        const li = e.target.closest("li[data-valeur]");
        if (li) { e.preventDefault(); choisir(li.dataset.valeur); }
      });
      ul.addEventListener("click", (e) => {
        const li = e.target.closest("li[data-valeur]");
        if (li && !panneau.hidden) choisir(li.dataset.valeur);
      });
      boite.addEventListener("focusout", (e) => { if (!boite.contains(e.relatedTarget) && !panneau.hidden && e.relatedTarget) fermer(false); });
      majBouton();
    });
  }

  /** Barre fixe en bas de l'écran, visible tant que des modifications ne sont pas enregistrées. */
  _rendreBarreEnregistrement() {
    if (!this._config || !this._modifie) return "";
    const erreurs = this._erreursGlobales();
    return `<div class="barre-enregistrement" role="status">
      <div><strong>${tr("Modifications non enregistrées")}</strong>
        <span>${erreurs.length ? tr("Corrigez les erreurs signalées pour pouvoir enregistrer.") : tr("Rien n'est appliqué aux chauffages tant que vous n'avez pas cliqué sur « Enregistrer ».")}</span></div>
      <div class="actions">
        <button data-action="annuler">${tr("Annuler les modifications")}</button>
        <button class="principal ${this._enCours ? "occupe" : ""}" data-action="enregistrer" aria-busy="${this._enCours}" ${erreurs.length || this._enCours ? "disabled" : ""}>${this._enCours ? `<span class="roue" aria-hidden="true"></span>${tr("Enregistrement…")}` : tr("Enregistrer")}</button>
      </div></div>`;
  }

  /** Bandeau du profil (0.19.0) : ce que l'utilisateur peut modifier ici. */
  _rendreBandeauDroits() {
    const d = this._droits;
    if (!this._etat || d.reglages) return "";
    const texte = d.plannings
      ? tr("Profil « {nom} » : vous pouvez modifier les onglets Plannings, Saisons et Modèles. Les autres onglets sont en lecture seule.", { nom: tr(d.nom) })
      : tr("Profil « {nom} » : lecture seule. Vous pouvez consulter la configuration, l'analyse et le journal, sans les modifier.", { nom: tr(d.nom) });
    return `<div class="message info bandeau-droits">${esc(texte)}</div>`;
  }

  /** Indicateur d'état de l'enregistrement, affiché dans l'en-tête. */
  _rendreIndicateur() {
    if (!this._config) return "";
    if (this._modifie) return `<span class="indicateur attente">${tr("● Non enregistré")}</span>`;
    const heure = DERNIER_ENREGISTREMENT
      ? ` à ${DERNIER_ENREGISTREMENT.toLocaleTimeString(LOCALE(), { hour: "2-digit", minute: "2-digit" }).replace(":", "h")}` : "";
    return `<span class="indicateur ok">✓ ${tr("Tout est enregistré")}${heure}</span>`;
  }

  /** En-tête : titre, état, onglets et boutons d'enregistrement. */
  _rendreEntete() {
    const etat = this._etat;
    const resume = etat ? [
      NOMS_SAISONS[etat.saison] || "Saison inconnue",
      etat.tempo?.couleur ? `Tempo ${etat.tempo.couleur}${etat.tempo.heures_creuses == null ? "" : etat.tempo.heures_creuses ? " · HC" : " · HP"}` : null,
      `${LIBELLES_EFFECTIFS[etat.modes.effectif] || ""}${etat.modes.demande === "automatique" ? ` (${tr("auto")})` : etat.modes.demande === "present_force" ? ` (${tr("forcé")})` : etat.modes.demande === "invite" ? ` (${tr("invité")})` : ""}`,
    ].filter(Boolean).map(esc).join(" · ") : "";
    const erreurs = this._config ? this._erreursGlobales() : [];
    const message = this._message
      ? `<div class="message ${this._message.type}">${esc(this._message.texte)}</div>` : "";
    const aCompleter = this._config ? this._nombreACompleter() : 0;
    const onglets = ONGLETS.map(([id, libelle, lot]) =>
      `<button class="onglet ${this._onglet === id ? "actif" : ""}" data-action="onglet" data-valeur="${id}">${esc(libelle)}${lot ? ` <small>${lot}</small>` : ""}${
        id === "chauffages" && aCompleter ? ` <span class="pastille-alerte" title="${tr("Chauffages à compléter")}">${aCompleter}</span>` : ""}</button>`).join("");
    return `<header>
        <div class="logo" aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 3c2 3 5 5 5 9a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-8z"/></svg></div>
        <div class="titre"><h1>${tr("Chauffage intelligent sur mesure")}</h1><p class="aide">${resume}</p></div>
        <nav aria-label="${tr("Onglets de configuration")}">${onglets}</nav>
        <div class="actions">${this._rendreIndicateur()}</div>
      </header>
      ${this._rendreBandeauDroits()}
      ${erreurs.length && this._modifie ? `<div class="message erreur">${erreurs.map(esc).join("<br>")}</div>` : ""}
      ${message}`;
  }

  /** Contenu de l'onglet actif. */
  _rendreOnglet() {
    switch (this._onglet) {
      case "general": return this._rendreGeneral();
      case "plannings": return this._rendrePlannings();
      case "saisons": return this._rendreProgrammes();
      case "modeles": return this._rendreModeles();
      case "chauffages": return this._rendreChauffages();
      case "journal": return this._rendreJournal();
      case "a_propos": return this._rendreAPropos();
      case "energie": return this._rendreEnergie();
      case "analyse": return this._rendreAnalyse();
      case "presence": return `${this._rendrePresence()}${this._rendreVacances()}`;
      case "ouvertures": return this._rendreOuvertures();
      case "solaire": return this._rendreSolaire();
      default: return "";
    }
  }

  /** Onglet d'un lot suivant. */
  _rendreAVenir(titre, texte) {
    return `<div class="carte"><h2>${esc(titre)}</h2><p class="aide">${esc(texte)}</p></div>`;
  }

  /** Mini-frise d'une journée de plages (barre colorée). */
  _frise(plages, hauteur = 8, etiquettes = false) {
    if (!plages?.length) return `<div class="frise vide" style="height:${hauteur}px"></div>`;
    const segments = plages.map((p, i) => {
      const fin = i + 1 < plages.length ? plages[i + 1].debut : 1440;
      const largeur = ((fin - p.debut) / 1440) * 100;
      const texte = etiquettes && largeur > 5 ? textePlage(p) : "";
      return `<div style="width:${largeur}%;background:${couleurPlage(p)}">${texte}</div>`;
    }).join("");
    return `<div class="frise" style="height:${hauteur}px">${segments}</div>`;
  }

  // Onglet Général -------------------------------------------------------------------

  /** Réglages généraux. */
  _rendreGeneral() {
    const r = this._config.reglages;
    const capteurs = Object.keys(this._hass.states).filter((e) => e.startsWith("sensor.") && NOMS_SAISONS[this._hass.states[e].state]);
    if (!capteurs.includes(r.entite_saison)) capteurs.unshift(r.entite_saison);
    const absence = SAISONS.map(([s, nom]) => `<label class="champ"><span>${nom}</span>
        <input type="number" step="0.5" value="${r.consigne_absence[s] ?? ""}" data-champ="reglage" data-cle="consigne_absence" data-saison="${s}"> °C</label>`).join("");
    return `<div class="grille2">
      <section class="carte">
        <h2>${tr("Sources")}</h2>
        <label class="champ col"><span>${tr("Capteur de saison")}</span>
          <select data-champ="reglage" data-cle="entite_saison">${capteurs.map((e) => `<option ${e === r.entite_saison ? "selected" : ""}>${esc(e)}</option>`).join("")}</select></label>
        <p class="aide">${tr("Sa valeur (spring / summer / autumn / winter, ou printemps / été / automne / hiver) choisit le programme saisonnier de chaque modèle.")}
          ${this._etat ? (this._etat.saison
            ? tr("Lue en ce moment : <strong>{saison}</strong>.", { saison: esc(NOMS_SAISONS[this._etat.saison] || this._etat.saison) })
            : `<strong class="avertissement">${tr("Saison non reconnue (valeur lue : « {valeur} ») : tous les chauffages sont à l'arrêt.", { valeur: esc(this._etat.saison_brute ?? tr("aucune")) })}</strong>`) : ""}</p>
        <h2>${tr("Banc d'essai")}</h2>
        ${this._selectEntite("entite_heure_simulee", tr("Heure simulée des plannings"), (e) => e.startsWith("input_datetime.") && this._hass.states[e].attributes.has_date && this._hass.states[e].attributes.has_time)}
        <p class="aide">${tr("Pour les essais seulement : les plannings partent de l'heure de cet input_datetime (date et heure), puis avancent au rythme réel. Les délais (absence, cycles, ouvertures, cascade) restent en temps réel. Laisser « Aucune » en production.")}
          ${this._etat?.horloge ? tr("Heure des plannings en ce moment : <strong>{heure}</strong>.", { heure: esc(new Date(this._etat.horloge).toLocaleString(LOCALE(), { weekday: "long", hour: "2-digit", minute: "2-digit" })) }) : ""}</p>
        <h2>Tempo</h2>
        <label class="champ"><span>${tr("Source")}</span><select data-champ="reglage-tempo" data-cle="source">
          <option value="capteurs" ${r.tempo.source === "capteurs" ? "selected" : ""}>${tr("Capteurs Home Assistant (intégration RTE Tempo ou autre)")}</option>
          <option value="api" ${r.tempo.source === "api" ? "selected" : ""}>${tr("Service en ligne intégré (api-couleur-tempo.fr, sans autre intégration)")}</option>
        </select></label>
        ${r.tempo.source === "api" ? `
        <label class="champ"><span>${tr("Offre")}</span><select data-champ="reglage-tempo" data-cle="offre">
          ${Object.entries(OFFRES_TEMPO).map(([k, o]) => `<option value="${k}" ${r.tempo.offre === k ? "selected" : ""}>${esc(tr(o.nom))}</option>`).join("")}
        </select></label>
        <p class="aide">${tr("Les jours bleus, blancs et rouges sont ceux de RTE pour toutes les offres ; l'offre préremplit les heures creuses et le choix des prix. Vérifiez-les sur votre contrat : elles restent modifiables. Pour une offre autre qu'EDF, saisissez vos prix dans la grille Tempo de l'onglet Énergie.")}</p>
        <label class="champ"><span>${tr("Adresse du service")}</span><input type="url" value="${esc(r.tempo.url)}" data-champ="reglage-tempo" data-cle="url" style="min-width:320px"></label>
        <div class="ligne-champs">
          <label class="champ"><span>${tr("Heures creuses de")}</span><input type="time" value="${esc(r.tempo.hc_debut)}" data-champ="reglage-tempo" data-cle="hc_debut"></label>
          <label class="champ"><span>${tr("à")}</span><input type="time" value="${esc(r.tempo.hc_fin)}" data-champ="reglage-tempo" data-cle="hc_fin"></label>
          <label class="champ"><span>${tr("Début du jour Tempo")}</span><input type="time" value="${esc(r.tempo.debut_jour)}" data-champ="reglage-tempo" data-cle="debut_jour"></label>
          <label class="champ"><span>${tr("Couleur du lendemain attendue à")}</span><input type="time" value="${esc(r.tempo.heure_publication)}" data-champ="reglage-tempo" data-cle="heure_publication"></label>
        </div>
        <div class="ligne-champs">
          <label class="champ"><span>${tr("Relecture toutes les")}</span><input type="number" min="15" step="5" value="${r.tempo.intervalle_min}" data-champ="reglage-tempo" data-cle="intervalle_min"> min</label>
          <label class="champ"><span>${tr("Après une erreur, nouvel essai toutes les")}</span><input type="number" min="1" step="1" value="${r.tempo.reessai_min}" data-champ="reglage-tempo" data-cle="reessai_min"> min</label>
        </div>
        <label class="champ"><input type="checkbox" ${r.tempo.prix_auto ? "checked" : ""} data-champ="reglage-tempo" data-cle="prix_auto">
          <span>${tr("Prendre les tarifs Tempo du service (tarif réglementé EDF ; sinon la grille saisie dans Énergie)")}</span></label>
        <p class="aide">${tr("Le jour Tempo va de 6 h au lendemain 6 h (couleur RTE), même si les heures creuses de l'offre finissent plus tard. Les couleurs sont gardées en mémoire : une coupure d'Internet ne change rien tant que la couleur du jour est connue (elle l'est dès la veille vers 11 h). L'intégration crée ses propres capteurs Tempo (couleur du jour et du lendemain, heures creuses, prix du kWh, jours restants, source en défaut) : l'intégration RTE Tempo n'est plus nécessaire.")}</p>` : `
        ${this._selectEntite("entite_tempo_couleur", tr("Couleur du jour"), (e) => e.startsWith("sensor."))}
        ${this._selectEntite("entite_tempo_hc", tr("Heures creuses (on = HC)"), (e) => e.startsWith("binary_sensor.") || e.startsWith("input_boolean."))}`}
        <p class="aide">${tr("Lu en ce moment :")} <strong>${esc(this._texteTempo())}</strong>${tr(". La grille de chaque chauffage se règle dans l'onglet Chauffages.")}</p>
        ${this._etat?.tempo?.alerte ? `<p class="aide"><strong class="avertissement">${esc(this._etat.tempo.alerte)}</strong></p>` : ""}
        <label class="champ"><input type="checkbox" ${r.ignorer_tempo ? "checked" : ""} data-champ="reglage" data-cle="ignorer_tempo">
          <span>${tr("Ignorer Tempo (toutes les grilles sont considérées comme vraies)")}</span></label>
        <label class="champ"><input type="checkbox" ${r.tempo_indisponible_vrai ? "checked" : ""} data-champ="reglage" data-cle="tempo_indisponible_vrai">
          <span>${tr("Si Tempo est indisponible : laisser chauffer (réglage par défaut ; chaque chauffage peut avoir le sien dans l'onglet Chauffages)")}</span></label>
        <h2>${tr("Température extérieure")}</h2>
        ${this._selectEntite("entite_temp_ext", tr("Capteur"), (e) => e.startsWith("sensor.") && this._hass.states[e].attributes.device_class === "temperature")}
        <p class="aide">${tr("Lu en ce moment :")} <strong>${this._etat?.temperature_exterieure ?? "—"} °C</strong>.</p>
        <label class="champ"><span>${tr("Hystérésis")}</span><input type="number" step="0.1" min="0" value="${r.temp_ext_hysteresis}" data-champ="reglage" data-cle="temp_ext_hysteresis"> °C</label>
        <label class="champ"><span>${tr("Confirmation")}</span><input type="number" step="1" min="0" value="${r.temp_ext_delai_min}" data-champ="reglage" data-cle="temp_ext_delai_min"> min</label>
        <p class="aide">${tr("Une condition ne change qu'après avoir dépassé le seuil de l'hystérésis pendant toute la durée de confirmation.")}</p>
        <label class="champ"><input type="checkbox" ${r.temp_ext_indisponible_vrai ? "checked" : ""} data-champ="reglage" data-cle="temp_ext_indisponible_vrai">
          <span>${tr("Si le capteur est indisponible : laisser chauffer")}</span></label>
        <h2>${tr("Chute brutale de température")}</h2>
        <label class="champ"><span>${tr("Chute de")}</span><input type="number" step="0.1" min="0" value="${r.chute_seuil}" data-champ="reglage" data-cle="chute_seuil"> ${tr("°C en 5 min")}</label>
        <label class="champ"><span>${tr("Attente")}</span><input type="number" step="1" min="0" value="${r.chute_gel_min}" data-champ="reglage" data-cle="chute_gel_min"> min</label>
        <p class="aide">${tr("Après une chute brutale (porte ouverte…), aucune nouvelle commande n'est envoyée à ce chauffage pendant l'attente. 0 °C : désactivé.")}</p>
        <h2>${tr("Consignes")}</h2>
        <label class="champ"><span>${tr("Pas de consigne")}</span>
          <select data-champ="reglage" data-cle="pas_consigne">${[0.5, 1].map((p) => `<option value="${p}" ${r.pas_consigne === p ? "selected" : ""}>${String(p).replace(".", ",")} °C</option>`).join("")}</select></label>
        <p class="aide">${tr("Utilisé quand un thermostat ne déclare pas son propre pas ; sinon la consigne est arrondie à son pas.")}</p>
        <label class="champ"><input type="checkbox" ${r.reimposer_arret ? "checked" : ""} data-champ="reglage" data-cle="reimposer_arret">
          <span>${tr("Mode Arrêt : rééteindre un thermostat rallumé à la main")}</span></label>
        <label class="champ"><span>${tr("Retour de l'appareil ignoré pendant")}</span><input type="number" step="10" min="0" max="900" value="${r.delai_echo_s}" data-champ="reglage" data-cle="delai_echo_s"> s</label>
        <p class="aide">${tr("Certaines climatisations (pilotées par le cloud) renvoient leur état quelques secondes après une commande : ce retour n'est pas pris pour un réglage manuel pendant ce délai après chaque commande de l'intégration. Un réglage manuel est gardé jusqu'à la plage suivante, ou jusqu'au changement de période Tempo pour un chauffage soumis à Tempo. 0 = désactivé.")}</p>
      </section>
      <section class="carte">
        <h2>${tr("Mode Absent : consigne par saison")}</h2>
        <div class="liste-champs">${absence}</div>
        <p class="aide">${tr("Appliquée à tous les chauffages quand tout le monde est absent (été : consigne de climatisation).")}</p>
        <h2>${tr("Mode Invité")}</h2>
        <label class="champ"><span>${tr("Consigne générale")}</span><input type="number" step="0.5" value="${r.consigne_invite}" data-champ="reglage" data-cle="consigne_invite"> °C</label>
        <label class="champ"><span>${tr("Durée par défaut")}</span><input type="number" step="0.25" min="0.25" value="${r.duree_invite_h}" data-champ="reglage" data-cle="duree_invite_h"> h</label>
        <p class="aide">${tr("Les chauffages concernés et leur consigne propre se choisissent dans l'onglet Chauffages.")}</p>
      </section>
    </div>
    ${this._droits.reglages ? this._rendreDroits() : ""}`;
  }

  /**
   * Droits des utilisateurs (0.19.0) : un profil par utilisateur Home Assistant.
   * La liste des utilisateurs est lue une fois (commande config/auth/list, réservée aux administrateurs).
   */
  _rendreDroits() {
    const d = this._config.droits;
    const profils = (this._etat?.profils || Object.keys(DESCRIPTION_PROFILS).map((p) => [p, p.charAt(0).toUpperCase() + p.slice(1)])).map(([p, l]) => [p, tr(l)]);
    const nom = Object.fromEntries(profils);
    if (this._utilisateurs === undefined) {
      this._utilisateurs = null; // lecture en cours
      this._hass.callWS({ type: "config/auth/list" })
        .then((liste) => { this._utilisateurs = liste.filter((u) => !u.system_generated); })
        .catch((erreur) => { this._utilisateurs = { erreur: erreur.message || String(erreur) }; })
        .finally(() => this._rendreSiLibre());
    }
    const u = this._utilisateurs;
    let lignes;
    if (u === null) lignes = `<tr><td colspan="2" class="aide">${tr("Lecture des utilisateurs…")}</td></tr>`;
    else if (u.erreur) lignes = `<tr><td colspan="2" class="aide">${tr("Utilisateurs illisibles : {erreur}", { erreur: esc(u.erreur) })}</td></tr>`;
    else {
      // Utilisateurs supprimés de Home Assistant mais encore listés : affichés pour pouvoir les retirer
      const connus = new Set(u.map((x) => x.id));
      const absents = Object.keys(d.utilisateurs).filter((id) => !connus.has(id)).map((id) => ({ id, name: tr("Utilisateur supprimé ({id}…)", { id: id.slice(0, 8) }), absent: true }));
      lignes = [...u, ...absents].sort((a, b) => (a.name || "").localeCompare(b.name || "", "fr")).map((x) => {
        const admin = (x.group_ids || []).includes("system-admin");
        const choix = admin
          ? `<strong>${esc(nom.administrateur)}</strong> <span class="aide">${tr("(administrateur de Home Assistant)")}</span>`
          : `<select data-champ="droit-utilisateur" data-cle="${esc(x.id)}" aria-label="${esc(tr("Profil de {nom}", { nom: x.name || x.username || x.id }))}">
              <option value="">${tr("Par défaut ({profil})", { profil: esc(nom[d.defaut] || d.defaut) })}</option>
              ${profils.map(([p, l]) => `<option value="${p}" ${d.utilisateurs[x.id] === p ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
        return `<tr><td>${esc(x.name || x.username || x.id)}${x.is_active === false ? ` <span class="aide">${tr("(désactivé)")}</span>` : ""}${x.absent ? "" : x.username ? ` <span class="aide">${esc(x.username)}</span>` : ""}</td><td>${choix}</td></tr>`;
      }).join("");
    }
    return `<section class="carte" data-rubrique="droits">
      <h2>${tr("Droits des utilisateurs")}</h2>
      <p class="aide">${tr("Chaque profil ajoute des droits au précédent. Les droits portent sur l'intégration (carte, panneau, services, sélecteurs) ; un réglage fait directement sur un thermostat reste respecté jusqu'à la plage suivante. Une automatisation n'est jamais limitée.")}</p>
      <table class="tableau"><tbody>${profils.map(([p, l]) => `<tr><td><strong>${esc(l)}</strong></td><td>${esc(DESCRIPTION_PROFILS[p] || "")}</td></tr>`).join("")}</tbody></table>
      <label class="champ"><span>${tr("Profil des utilisateurs non listés")}</span>
        <select data-champ="droits-defaut">${profils.filter(([p]) => p !== "administrateur").map(([p, l]) => `<option value="${p}" ${d.defaut === p ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
      <table class="tableau"><thead><tr><th>${tr("Utilisateur")}</th><th>${tr("Profil")}</th></tr></thead><tbody>${lignes}</tbody></table>
      <p class="aide">${tr("Dès qu'un utilisateur est Superviseur ou Gestionnaire, l'entrée « Chauffage » apparaît dans la barre latérale de tous les utilisateurs ; ceux qui n'y ont pas droit y voient « Accès non autorisé » (chacun peut masquer cette entrée dans les réglages de sa barre latérale).")}</p>
    </section>`;
  }

  /** Liste déroulante d'entités pour un réglage général (garde la valeur actuelle même absente). */
  _selectEntite(cle, libelle, filtre) {
    const actuelle = this._config.reglages[cle] || "";
    const entites = Object.keys(this._hass.states).filter(filtre).sort();
    if (actuelle && !entites.includes(actuelle)) entites.unshift(actuelle);
    const options = entites.map((e) => `<option value="${esc(e)}" ${e === actuelle ? "selected" : ""}>${esc(this._hass.states[e]?.attributes.friendly_name || e)} (${esc(e)})</option>`).join("");
    return `<label class="champ col"><span>${libelle}</span><select data-champ="reglage" data-cle="${cle}"><option value="">${tr("— Aucune —")}</option>${options}</select></label>`;
  }

  /** Période Tempo lue par l'intégration, en clair. */
  _texteTempo() {
    const t = this._etat?.tempo;
    if (!t || !t.couleur || t.heures_creuses == null) return tr("indisponible");
    const couleur = (c) => COULEURS_TEMPO.find(([k]) => k === c)?.[1] || c;
    const demain = t.couleur_demain ? ` · ${tr("demain {couleur}", { couleur: couleur(t.couleur_demain) })}` : "";
    const lu = t.lu ? ` · ${tr("lu le {date}", { date: new Date(t.lu).toLocaleString(LOCALE(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) })}` : "";
    const memoire = t.etat === "degrade" ? ` (${tr("couleur en mémoire, service injoignable")})` : "";
    return `${couleur(t.couleur)} ${t.heures_creuses ? tr("heures creuses") : tr("heures pleines")}${demain}${lu}${memoire}`;
  }

  // Onglet Présence et modes -------------------------------------------------------------

  /**
   * Type d'interrupteur (lot 4) : impulsion ou bascule, position de repos d'une
   * bascule, fin du Présent forcé au retour d'une personne.
   */
  _optionsInterrupteur(inter, i, valeurs) {
    const type = inter.type || "impulsion";
    const repos = inter.etat_repos || "off";
    const domaine = inter.entity_id.split(".")[0];
    const commandable = ["switch", "input_boolean", "light", "select", "input_select"].includes(domaine);
    const choixRepos = valeurs.length
      ? `<select data-champ="interrupteur-option" data-index="${i}" data-cle="etat_repos" aria-label="${tr("Position de repos")}">
          ${valeurs.map((v) => `<option value="${esc(v)}" ${v === repos ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`
      : `<input value="${esc(repos)}" data-champ="interrupteur-option" data-index="${i}" data-cle="etat_repos" aria-label="${tr("Position de repos")}">`;
    return `<div class="ligne options-interrupteur">
        <label class="champ"><span>${tr("Type")}</span><select data-champ="interrupteur-option" data-index="${i}" data-cle="type">
          <option value="impulsion" ${type === "impulsion" ? "selected" : ""}>${tr("Impulsion (un appui = une action)")}</option>
          <option value="bascule" ${type === "bascule" ? "selected" : ""}>${tr("Bascule (reste en position on / off)")}</option></select></label>
        ${type === "bascule" ? `<label class="champ"><span>${tr("À minuit, remettre sur")}</span>${choixRepos}</label>` : ""}
        <label class="champ"><input type="checkbox" ${inter.fin_au_retour ? "checked" : ""} data-champ="interrupteur-option" data-index="${i}" data-cle="fin_au_retour"><span>${tr("Le Présent forcé se termine aussi au retour d'une personne")}</span></label>
      </div>
      <p class="aide">${inter.fin_au_retour ? tr("Le Présent forcé demandé par cet interrupteur dure jusqu'à minuit ou jusqu'au retour d'une personne.") : tr("Le Présent forcé demandé par cet interrupteur dure jusqu'à minuit.")}
        ${type === "bascule" ? (commandable ? tr("À minuit, l'intégration remet l'interrupteur dans sa position de repos (sans déclencher d'action).")
          : `<strong class="avertissement">${tr("Cette entité ne peut pas être commandée : elle ne pourra pas être remise au repos à minuit.")}</strong>`) : ""}</p>`;
  }

  /** Personnes suivies, délai avant absence, interrupteurs physiques. */
  _rendrePresence() {
    const r = this._config.reglages;
    const lus = this._etat?.presence?.personnes || [];
    const capteursDistance = Object.keys(this._hass.states).filter((e) => e.startsWith("sensor.") && ["m", "km", "mi", "ft", "yd"].includes(this._hass.states[e].attributes.unit_of_measurement)).sort();
    const personnes = r.personnes.map((p, i) => {
      const lu = lus[i];
      const etatLu = !lu ? "" : lu.present == null ? tr("inconnu") : `${lu.present ? tr("présent") : tr("absent")}${lu.distance_km != null ? ` · ${Number(lu.distance_km).toLocaleString(LOCALE())} km` : ""}`;
      const options = [p.capteur_distance, ...capteursDistance].filter((e, k, t) => e && t.indexOf(e) === k)
        .map((e) => `<option value="${esc(e)}" ${e === p.capteur_distance ? "selected" : ""}>${esc(this._hass.states[e]?.attributes.friendly_name || e)}</option>`).join("");
      return `<div class="carte-interne">
        <div class="ligne"><strong>${esc(p.nom || this._hass.states[p.entity_id]?.attributes.friendly_name || p.entity_id)}</strong>
          <span class="aide" title="${esc(p.entity_id)}">${etatLu ? esc(etatLu) : ""}</span>
          <button class="icone" data-action="retirer-personne" data-index="${i}" aria-label="${tr("Retirer")}">✕</button></div>
        <div class="grille3">
          <label class="champ col"><span>${tr("Nom d'affichage")}</span><input value="${esc(p.nom || "")}" data-champ="personne" data-index="${i}" data-cle="nom"></label>
          <label class="champ col"><span>${tr("Capteur de distance au domicile")}</span><select data-champ="personne" data-index="${i}" data-cle="capteur_distance">
            <option value="">${tr("— Aucun (état « à la maison ») —")}</option>${options}</select></label>
          <label class="champ"><span>${tr("Rayon de présence")}</span><input type="number" step="1" min="0" value="${p.rayon_km}" data-champ="personne" data-index="${i}" data-cle="rayon_km"> km</label>
        </div>
        ${this._rendreAnticipation(p, i)}</div>`;
    }).join("");
    const suivies = new Set(r.personnes.flatMap((p) => [p.entity_id, p.capteur_distance]));
    const nom = (e) => esc(this._hass.states[e]?.attributes.friendly_name || e);
    const personnesHA = Object.keys(this._hass.states).filter((e) => e.startsWith("person.") && !suivies.has(e)).sort();
    const capteursLibres = capteursDistance.filter((e) => !suivies.has(e));
    const ajoutPersonne = personnesHA.length || capteursLibres.length
      ? `<div class="ligne"><select id="nouvelle-personne" aria-label="${tr("Personne ou capteur à suivre")}">
          ${personnesHA.length ? `<optgroup label="${tr("Personnes de Home Assistant")}">${personnesHA.map((e) => `<option value="${esc(e)}">${nom(e)}</option>`).join("")}</optgroup>` : ""}
          ${capteursLibres.length ? `<optgroup label="${tr("Capteurs de distance seuls")}">${capteursLibres.map((e) => `<option value="${esc(e)}">${nom(e)}</option>`).join("")}</optgroup>` : ""}
        </select><button class="petit" data-action="ajouter-personne">${tr("Ajouter")}</button></div>
        <p class="aide">${tr("Une personne peut être une entité « person » ou simplement un capteur de distance au domicile.")}</p>`
      : `<p class="aide">${tr("Aucune personne ni capteur de distance disponible : toutes les entités « person » et tous les capteurs de distance sont déjà suivis.")}</p>`;

    const interrupteurs = r.interrupteurs.map((inter, i) => {
      const etat = this._hass.states[inter.entity_id];
      const valeurs = valeursInterrupteur(this._hass, inter.entity_id);
      const choixMode = (attributs, mode) => `<select ${attributs} aria-label="${tr("Mode déclenché")}">
          <option value="" ${mode ? "" : "selected"}>${tr("— Rien —")}</option>
          ${MODES_INTERRUPTEUR.map(([m, l]) => `<option value="${m}" ${m === mode ? "selected" : ""}>${l}</option>`).join("")}</select>`;
      const actuel = etat ? tr("État actuel : « {etat} »", { etat: esc(inter.entity_id.startsWith("event.") ? etat.attributes.event_type ?? tr("aucun") : etat.state) }) : tr("Entité introuvable");
      let corps;
      if (valeurs.length) {
        // États connus : un tableau « quand l'interrupteur passe à … → mode ».
        const lignes = valeurs.map((v) => `<tr><td>${tr("Quand il passe à")} <strong>« ${esc(v)} »</strong></td><td>→</td>
          <td>${choixMode(`data-champ="interrupteur-etat" data-index="${i}" data-valeur="${esc(v)}"`, inter.actions[v])}</td></tr>`).join("");
        // Actions orphelines (valeur que l'interrupteur n'envoie pas) : signalées, à supprimer.
        const orphelines = Object.keys(inter.actions).filter((k) => !valeurs.includes(k)).map((k) => `<p class="aide avertissement">
          ${tr("« {valeur} » n'est pas un état de cet interrupteur : cette action ne se déclenchera jamais.", { valeur: esc(k) })}
          <button class="icone petit" data-action="retirer-action" data-index="${i}" data-cle="${esc(k)}" aria-label="${tr("Supprimer")}">✕</button></p>`).join("");
        corps = `<table class="etats"><tbody>${lignes}</tbody></table>${orphelines}`;
      } else {
        // États inconnus (capteur texte) : saisie libre de la valeur.
        const lignes = Object.entries(inter.actions).map(([cle, mode]) => `<div class="plage">
            <span>${tr("Quand il passe à")}</span>
            <input value="${esc(cle)}" data-champ="interrupteur-action" data-index="${i}" data-cle="${esc(cle)}" data-role="valeur" aria-label="${tr("État reçu")}">
            <span>→</span>
            ${choixMode(`data-champ="interrupteur-action" data-index="${i}" data-cle="${esc(cle)}" data-role="mode"`, mode)}
            <button class="icone" data-action="retirer-action" data-index="${i}" data-cle="${esc(cle)}" aria-label="${tr("Retirer")}">✕</button></div>`).join("");
        corps = `<p class="aide">${tr("Les états possibles de cette entité ne sont pas connus : saisissez l'état exact qu'elle prend.")}</p>
          <div class="plages">${lignes}</div>
          <button class="ajout" data-action="ajouter-action" data-index="${i}">${tr("+ Ajouter un état")}</button>`;
      }
      return `<div class="carte-interne">
        <div class="ligne"><strong title="${esc(inter.entity_id)}">${esc(etat?.attributes.friendly_name || inter.entity_id)}</strong><span class="aide">${actuel}</span>
          <button class="icone" data-action="retirer-interrupteur" data-index="${i}" aria-label="${tr("Retirer")}">✕</button></div>
        ${this._optionsInterrupteur(inter, i, valeurs)}
        ${corps}</div>`;
    }).join("");
    const domaines = ["event.", "sensor.", "select.", "input_select.", "switch.", "binary_sensor.", "input_boolean."];
    const utilises = new Set(r.interrupteurs.map((x) => x.entity_id));
    const candidats = Object.keys(this._hass.states).filter((e) => domaines.some((d) => e.startsWith(d)) && !utilises.has(e)).sort();
    const ajoutInter = `<div class="ligne"><select id="nouvel-interrupteur" aria-label="${tr("Interrupteur à ajouter")}">${candidats.map((e) => `<option value="${esc(e)}" title="${esc(e)}">${esc(this._hass.states[e].attributes.friendly_name || e)}</option>`).join("")}</select>
      <button class="petit" data-action="ajouter-interrupteur">${tr("Ajouter")}</button></div>`;

    const maison = this._etat?.presence?.maison;
    return `<div class="grille2">
      <section class="carte">
        <h2>${tr("Personnes suivies")}</h2>
        <p class="aide">${tr("Maison en ce moment :")} <strong>${maison == null ? tr("présence inconnue (considérée comme présente)") : maison ? tr("quelqu'un est là") : tr("tout le monde est absent")}</strong>.</p>
        ${personnes || `<p class="aide">${tr("Aucune personne suivie : le mode Absent ne s'active jamais.")}</p>`}
        <h3>${tr("Ajouter une personne")}</h3>${ajoutPersonne}
        <h3>${tr("Passage en Absent")}</h3>
        <label class="champ"><span>${tr("Délai")}</span><input type="number" step="1" min="0" value="${r.delai_absence_min}" data-champ="reglage" data-cle="delai_absence_min"> min</label>
        <p class="aide">${tr("Absent quand toutes les personnes sont hors de leur rayon depuis ce délai ; Présent dès qu'une personne revient. Sans capteur de distance, c'est l'état « à la maison » de la personne qui compte.")}</p>
        <h3>${tr("Anticipation du retour (réglages communs)")}</h3>
        <label class="champ"><span>${tr("Historique")}</span><input type="number" step="1" min="1" value="${r.anticipation.historique_jours}" data-champ="anticip-reglage" data-cle="historique_jours"> ${tr("jours")}</label>
        <label class="champ"><span>${tr("Retours nécessaires")}</span><input type="number" step="1" min="1" value="${r.anticipation.retours_min}" data-champ="anticip-reglage" data-cle="retours_min"> ${tr("par jour de la semaine")}</label>
        <label class="champ"><span>${tr("Abandon après")}</span><input type="number" step="5" min="0" value="${r.anticipation.retard_max_min}" data-champ="anticip-reglage" data-cle="retard_max_min"> ${tr("min de retard")}</label>
        <p class="aide">${tr("En mode Absent, le planning reprend « préavance » minutes avant l'heure de retour prévue (préavance réglée dans chaque chauffage). Sans retour après le délai d'abandon, la consigne d'absence revient.")}</p>
      </section>
      <section class="carte">
        <h2>${tr("Interrupteurs physiques")}</h2>
        <p class="aide">${tr("Pour chaque état que l'interrupteur peut prendre (on / off, option d'une liste, type d'appui d'un bouton), choisissez le mode déclenché")} <strong>${tr("quand il passe à cet état")}</strong>${tr(". « Rien » : l'état est ignoré. Une action est déclenchée quand l'interrupteur passe à cet état (pour une liste, choisir à nouveau la même option compte aussi). Le mode Arrêt ne peut pas être piloté par un interrupteur, ni quitté par lui.")}</p>
        ${interrupteurs}
        <h3>${tr("Ajouter un interrupteur")}</h3>${ajoutInter}
      </section>
    </div>`;
  }

  /** Bloc « Anticipation du retour » d'une personne. */
  _rendreAnticipation(p, i) {
    const info = this._etat?.retours?.[p.entity_id];
    const seuil = p.seuil_anticipation_km != null && p.seuil_anticipation_km > p.rayon_km ? p.seuil_anticipation_km : p.rayon_km + 10;
    const etat = !p.anticipation ? "" : info?.rapproche ? tr("se rapproche en ce moment")
      : info?.prevue != null ? tr("retour prévu aujourd'hui à {heure} ({source})", { heure: texteHeure(info.prevue), source: info.source }) : tr("aucune heure de retour connue pour aujourd'hui");
    const heures = JOURS_COURTS.map((j, k) => `<label class="champ col jour-heure"><span>${j}</span>
      <input type="time" value="${p.heures_retour[k] != null ? versHeure(p.heures_retour[k]) : ""}" data-champ="personne-heure" data-index="${i}" data-jour="${k}" ${p.anticipation ? "" : "disabled"}></label>`).join("");
    return `<details ${p.anticipation ? "open" : ""}><summary>${tr("Anticipation du retour")}${p.anticipation ? ` — ${esc(etat)}` : ` (${tr("désactivée")})`}</summary>
      <label class="champ"><input type="checkbox" ${p.anticipation ? "checked" : ""} data-champ="personne" data-index="${i}" data-cle="anticipation"><span>${tr("Anticiper le retour de cette personne")}</span></label>
      <label class="champ"><span>${tr("Seuil de rapprochement")}</span><input type="number" step="1" min="0" value="${p.seuil_anticipation_km ?? ""}" placeholder="${p.rayon_km + 10}" data-champ="personne" data-index="${i}" data-cle="seuil_anticipation_km" ${p.anticipation ? "" : "disabled"}> km
        <small class="aide">${tr("(effectif : {distance} km, toujours plus grand que le rayon)", { distance: Number(seuil).toLocaleString(LOCALE()) })}</small></label>
      <p class="aide">${tr("Heure de retour manuelle par jour, utilisée tant qu'il y a moins de {n} retours enregistrés ce jour-là", { n: this._config.reglages.anticipation.retours_min })}${info ? ` (${tr("{n} retours enregistrés en tout", { n: info.retours })})` : ""} :</p>
      <div class="heures-retour">${heures}</div>
      <label class="champ"><input type="checkbox" ${p.preferer_manuel ? "checked" : ""} data-champ="personne" data-index="${i}" data-cle="preferer_manuel" ${p.anticipation ? "" : "disabled"}><span>${tr("Toujours utiliser l'heure manuelle quand elle existe")}</span></label>
    </details>`;
  }

  /** Options d'une liste d'entités (garde la valeur actuelle même si elle n'existe plus). */
  _optionsEntites(filtre, actuelle, aucune = "— Aucune —") {
    const entites = Object.keys(this._hass.states).filter(filtre).sort();
    if (actuelle && !entites.includes(actuelle)) entites.unshift(actuelle);
    return `<option value="">${aucune}</option>` + entites.map((e) => `<option value="${esc(e)}" ${e === actuelle ? "selected" : ""}>${esc(this._hass.states[e]?.attributes.friendly_name || e)} (${esc(e)})</option>`).join("");
  }

  // Onglet Ouvertures ---------------------------------------------------------------------

  /** Capteurs d'ouverture affectés à chaque chauffage, délais généraux. */
  _rendreOuvertures() {
    const r = this._config.reglages.ouvertures;
    const classes = ["window", "door", "opening", "garage_door"];
    const binaires = Object.keys(this._hass.states).filter((e) => e.startsWith("binary_sensor."));
    const tri = (e) => (classes.includes(this._hass.states[e].attributes.device_class) ? 0 : 1);
    const nom = (e) => esc(this._hass.states[e]?.attributes.friendly_name || e);
    const chauffages = [...this._config.chauffages].sort((a, b) => this._nomChauffage(a).localeCompare(this._nomChauffage(b))).map((ch, i) => {
      const puces = ch.ouvertures.map((e) => {
        const etat = this._hass.states[e]?.state;
        return `<span class="puce-capteur ${etat === "on" ? "ouvert" : ""}">${nom(e)} · ${etat === "on" ? tr("ouvert") : etat === "off" ? tr("fermé") : tr("indisponible")}
          <button class="icone petit" data-action="retirer-ouverture" data-valeur="${esc(ch.entity_id)}" data-cle="${esc(e)}" aria-label="${tr("Retirer")}">✕</button></span>`;
      }).join("");
      const libres = binaires.filter((e) => !ch.ouvertures.includes(e)).sort((a, b) => tri(a) - tri(b) || a.localeCompare(b));
      return `<div class="carte-interne"><div class="ligne"><strong>${esc(this._nomChauffage(ch))}</strong><span class="aide">${tr("{n} capteur(s)", { n: ch.ouvertures.length })}</span></div>
        <div class="puces">${puces || `<span class="aide">${tr("Aucun capteur.")}</span>`}</div>
        ${libres.length ? `<div class="ligne"><select id="ouv-${i}" aria-label="${tr("Capteur à ajouter")}">${libres.map((e) => `<option value="${esc(e)}">${nom(e)}${tri(e) ? "" : " ★"}</option>`).join("")}</select>
          <button class="petit" data-action="ajouter-ouverture" data-index="${i}" data-valeur="${esc(ch.entity_id)}">${tr("Ajouter")}</button></div>` : ""}</div>`;
    }).join("");
    return `<div class="grille2">
      <section class="carte">
        <h2>${tr("Détection d'ouverture")}</h2>
        <label class="champ"><input type="checkbox" ${r.actif ? "checked" : ""} data-champ="ouv-reglage" data-cle="actif"><span>${tr("Activer la détection d'ouverture")}</span></label>
        <label class="champ"><span>${tr("Ouvert depuis plus de")}</span><input type="number" step="0.5" min="0" value="${r.delai_ouverture_min}" data-champ="ouv-reglage" data-cle="delai_ouverture_min"> ${tr("min → action ci-dessous")}</label>
        <label class="champ"><span>${tr("Action à l'ouverture")}</span><select data-champ="ouv-reglage" data-cle="action">
          <option value="hors_gel" ${(r.action || "hors_gel") === "hors_gel" ? "selected" : ""}>${tr("Thermostat en hors-gel")}</option>
          <option value="arret_chauffage" ${r.action === "arret_chauffage" ? "selected" : ""}>${tr("Action d'arrêt du chauffage (off ou hors-gel selon le chauffage)")}</option></select></label>
        <label class="champ"><span>${tr("Fermé depuis plus de")}</span><input type="number" step="0.5" min="0" value="${r.delai_fermeture_min}" data-champ="ouv-reglage" data-cle="delai_fermeture_min"> ${tr("min → planning actif (ou mode Arrêt s'il est actif)")}</label>
        <p class="aide">${tr("Hors-gel : le thermostat reste en chauffe à sa température hors-gel (réglage du chauffage) ; un poêle s'arrête de lui-même sans attendre sa marche minimale. Une climatisation est éteinte.")}</p>
        <p class="aide">${tr("Un capteur peut couper plusieurs chauffages, et un chauffage peut avoir plusieurs capteurs. Un radiateur « hors-gel » passe à sa température hors-gel au lieu d'être éteint. Sans effet en mode Arrêt.")}</p>
      </section>
      <section class="carte"><h2>${tr("Capteurs par chauffage")}</h2><p class="aide">${tr("★ : capteur de fenêtre, porte ou ouverture.")}</p>${chauffages || `<p class="aide">${tr("Aucun chauffage géré.")}</p>`}</section>
    </div>`;
  }

  // Onglet Surplus solaire ------------------------------------------------------------------

  /** Source du surplus, réglages de la cascade et équipements participants. */
  _rendreSolaire() {
    const c = this._config;
    const r = c.reglages.solaire;
    const puissance = (e) => e.startsWith("sensor.") && ["W", "kW"].includes(this._hass.states[e].attributes.unit_of_measurement);
    const choix = (cle, libelle, filtre, aide = "") => `<label class="champ col"><span>${libelle}</span>
      <select data-champ="sol-reglage" data-cle="${cle}">${this._optionsEntites(filtre, r[cle])}</select>${aide ? `<small class="aide">${aide}</small>` : ""}</label>`;
    const nombre = (cle, libelle, unite, pas = 1) => `<label class="champ"><span>${libelle}</span><input type="number" step="${pas}" value="${r[cle]}" data-champ="sol-reglage" data-cle="${cle}"> ${unite}</label>`;
    const lu = this._etat?.solaire;
    const actifs = lu?.actifs || [];
    const lecture = !r.actif ? tr("Cascade désactivée.") : lu?.surplus_w == null ? tr("Pas encore de mesure (enregistrez puis patientez une minute).")
      : `${tr("Surplus {surplus} W · déficit {deficit} W", { surplus: Math.round(lu.surplus_w), deficit: Math.round(lu.deficit_w) })} — ${esc(lu.detail)}`;

    const equipements = [
      ...c.chauffages.map((ch) => ({ type: "chauffage", id: ch.entity_id, nom: this._nomChauffage(ch), s: ch.solaire })),
      ...c.relais.map((x) => ({ type: "relais", id: x.entity_id, nom: x.nom || this._hass.states[x.entity_id]?.attributes.friendly_name || x.entity_id, s: x.solaire, relais: x })),
    ].sort((a, b) => (b.s.participe - a.s.participe) || a.s.rang - b.s.rang || a.nom.localeCompare(b.nom));
    const nbParticipants = equipements.filter((e) => e.s.participe).length;
    // Autorisation générale (entité) : chaque équipement coché la suit ; les autres continuent quand elle est à « off ».
    const autorisation = r.entite_autorisation ? this._hass.states[r.entite_autorisation] : null;
    const nomAutorisation = r.entite_autorisation ? esc(autorisation?.attributes.friendly_name || r.entite_autorisation) : "";
    const autorisationOff = !!r.entite_autorisation && autorisation?.state !== "on";
    const suit = (e) => r.entite_autorisation ? `<label class="champ"><input type="checkbox" ${e.s.suit_autorisation !== false ? "checked" : ""} ${e.s.participe ? "" : "disabled"}
        data-champ="sol-part" data-type="${e.type}" data-id="${esc(e.id)}" data-cle="suit_autorisation"><span>${tr("commandé par « {entite} »", { entite: nomAutorisation })}${
        e.s.participe && e.s.suit_autorisation !== false && autorisationOff ? ` — <strong class="statut">${tr("arrêté (interrupteur à off)")}</strong>` : ""}</span></label>` : "";
    const champ = (e, cle, pas, actif = true) => `<input type="number" step="${pas}" value="${e.s[cle]}" data-champ="sol-part" data-type="${e.type}" data-id="${esc(e.id)}" data-cle="${cle}" ${actif && e.s.participe ? "" : "disabled"} aria-label="${cle}">`;
    const lignes = equipements.map((e) => {
      const options = e.relais ? this._hass.states[e.id]?.attributes.options : null;
      const valeur = (cle) => options
        ? `<select data-champ="relais" data-id="${esc(e.id)}" data-cle="${cle}">${options.map((o) => `<option ${o === e.relais[cle] ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`
        : `<input value="${esc(e.relais[cle])}" data-champ="relais" data-id="${esc(e.id)}" data-cle="${cle}" class="court">`;
      const cle = `${e.type}|${e.id}`;
      const rang = e.s.participe ? equipements.filter((x) => x.s.participe).indexOf(e) + 1 : null;
      return `<tr class="${e.s.participe ? "" : "inactif"}" ${e.s.participe ? `draggable="true" data-glisser="${esc(cle)}"` : ""}>
        <td class="poignee">${e.s.participe ? `<span class="rang" title="${tr("Glisser pour changer l'ordre")}">⠿ ${rang}</span>
          <span class="fleches"><button class="icone petit" data-action="monter-cascade" data-valeur="${esc(cle)}" ${rang === 1 ? "disabled" : ""} aria-label="${esc(tr("Monter {nom}", { nom: e.nom }))}">▲</button>
          <button class="icone petit" data-action="descendre-cascade" data-valeur="${esc(cle)}" ${rang === nbParticipants ? "disabled" : ""} aria-label="${esc(tr("Descendre {nom}", { nom: e.nom }))}">▼</button></span>` : ""}</td>
        <td><label class="champ"><input type="checkbox" ${e.s.participe ? "checked" : ""} data-champ="sol-part" data-type="${e.type}" data-id="${esc(e.id)}" data-cle="participe"><span>${esc(e.nom)}</span></label>
          <small class="aide">${e.type === "relais" ? (e.relais.quotidien?.chauffe_eau ? "Chauffe-eau" : "Relais") : "Thermostat"}${actifs.includes(e.id) ? ` · <strong class="statut">${tr("activé")}</strong>` : ""}</small>
          ${suit(e)}</td>
        <td>${champ(e, "puissance_w", 50)} W</td>
        <td>${e.type === "chauffage"
          ? `<label class="champ"><span>${tr("Pendant le surplus")}</span><select data-champ="sol-part" data-type="chauffage" data-id="${esc(e.id)}" data-cle="mode_consigne" ${e.s.participe ? "" : "disabled"}>
               <option value="fixe" ${e.s.mode_consigne === "fixe" ? "selected" : ""}>${tr("consigne fixe")}</option>
               <option value="bonus" ${e.s.mode_consigne !== "fixe" ? "selected" : ""}>${tr("planning + bonus")}</option></select></label>
             ${e.s.mode_consigne === "fixe" ? `${champ(e, "consigne_surplus", 0.5)} °C`
               : `+${champ(e, "bonus", 0.5)} °C · ${tr("max")} ${champ(e, "consigne_max", 0.5)} · ${tr("min clim")} ${champ(e, "consigne_min", 0.5)}`}
             ${e.s.participe && e.s.mode_consigne !== "fixe" && !(e.s.bonus > 0)
               ? `<small class="aide alerte">${tr("⚠ Bonus à 0 °C : activé par la cascade, ce chauffage gardera la consigne de son planning et ne consommera rien de plus. Choisissez « consigne fixe » pour un radiateur dédié au surplus.")}</small>` : ""}
             <label class="champ"><input type="checkbox" ${e.s.leve_conditions ? "checked" : ""} ${e.s.participe ? "" : "disabled"} data-champ="sol-part" data-type="chauffage" data-id="${esc(e.id)}" data-cle="leve_conditions"><span>${tr("quand le surplus l'active, ignorer Tempo et la température extérieure")}</span></label>`
          : `${tr("marche")} ${valeur("valeur_marche")} · ${tr("arrêt")} ${valeur("valeur_arret")}
             <button class="icone petit" data-action="retirer-relais" data-valeur="${esc(e.id)}" aria-label="${tr("Retirer le relais")}">✕</button>`}</td></tr>`;
    }).join("");
    const utilises = new Set(c.relais.map((x) => x.entity_id));
    const nomEntite = (e) => this._hass.states[e].attributes.friendly_name || e;
    const candidats = Object.keys(this._hass.states).filter((e) => ["switch.", "input_boolean.", "select.", "input_select."].some((d) => e.startsWith(d)) && !utilises.has(e))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));

    const source = () => `<div class="grille2">
      <section class="carte">
        <h2>${tr("Source du surplus")}</h2>
        <label class="champ"><input type="checkbox" ${r.actif ? "checked" : ""} data-champ="sol-reglage" data-cle="actif"><span>${tr("Activer le surplus solaire en cascade")}</span></label>
        <p class="aide">${tr("En ce moment :")} <strong>${lecture}</strong></p>
        <label class="champ col"><span>${tr("Mesure du surplus")}</span><select data-champ="sol-reglage" data-cle="source">
          <option value="injection" ${r.source === "injection" ? "selected" : ""}>${tr("Injection réseau autorisée : puissance réinjectée")}</option>
          <option value="estimation" ${r.source === "estimation" ? "selected" : ""}>${tr("Injection interdite : production estimée − consommation")}</option></select></label>
        ${choix("entite_reseau", tr("Puissance réseau"), puissance, r.source === "estimation" ? tr("Optionnel : un soutirage coupe la cascade.") : "")}
        <label class="champ"><input type="checkbox" ${r.reseau_positif_soutirage ? "checked" : ""} data-champ="sol-reglage" data-cle="reseau_positif_soutirage"><span>${tr("Valeur positive = soutirage (cas Victron)")}</span></label>
        ${r.source === "estimation" ? `${choix("entite_production", tr("Production potentielle"), (e) => e.startsWith("sensor."), tr("Estimation de production en W (SolarSense Victron) ou irradiance en W/m²."))}
          ${nombre("facteur_production", tr("Coefficient"), "×", 0.01)}
          <p class="aide">${tr("Le coefficient multiplie la valeur du capteur pour obtenir des watts :")}
            <strong>1</strong> ${tr("si le capteur donne déjà une production en W ; un peu moins de 1 (ex.")} <strong>0,95</strong>${tr(", comme l'automatisation actuelle) pour garder une marge de sécurité ; pour une irradiance en W/m², surface des panneaux × rendement (ex. 20 m² × 0,2 =")} <strong>4</strong>).</p>
          ${choix("entite_consommation", tr("Consommation de la maison"), puissance)}` : ""}
        ${choix("entite_batterie_puissance", tr("Puissance batterie (positive = charge)"), puissance, tr("Optionnel. La charge compte comme surplus, la décharge comme déficit."))}
        ${choix("entite_batterie_soc", tr("Charge de la batterie (%)"), (e) => e.startsWith("sensor.") && this._hass.states[e].attributes.unit_of_measurement === "%")}
        ${nombre("soc_min", tr("Rien sous"), "%")}
      </section>
      <section class="carte">
        <h2>${tr("Réglages de la cascade")}</h2>
        <label class="champ col"><span>${tr("Ordre de la cascade")}</span><select data-champ="sol-reglage" data-cle="mode_cascade">
          <option value="saut" ${r.mode_cascade !== "strict" ? "selected" : ""}>${tr("Priorité avec saut et retour")}</option>
          <option value="strict" ${r.mode_cascade === "strict" ? "selected" : ""}>${tr("Ordre strict des rangs")}</option></select></label>
        <p class="aide">${r.mode_cascade === "strict"
          ? tr("Le suivant dans l'ordre attend d'avoir sa place, même si un équipement plus bas tiendrait dans le surplus.")
          : tr("Si le prioritaire ne tient pas dans le surplus, le premier équipement suivant qui tient démarre. Dès que le surplus mesuré plus la puissance des moins prioritaires en marche couvre le prioritaire pendant le délai de retour, ils sont délogés à son profit.")}</p>
        ${r.mode_cascade !== "strict" ? `${nombre("delai_retour_min", tr("Retour confirmé pendant"), tr("min avant de déloger un moins prioritaire"), 0.5)}
        ${nombre("marche_min_delogement_min", tr("Marche minimale avant d'être délogé"), "min", 0.5)}` : ""}
        ${nombre("lissage_min", tr("Décider sur la moyenne des"), tr("dernières minutes (0 : valeur instantanée)"), 0.5)}
        <h3>${tr("Batterie tampon")}</h3>
        <p class="aide">${tr("Au-dessus de ce seuil de charge, un nuage passager est pris sur la batterie au lieu de couper un équipement. 0 % désactive le tampon. Sous « Rien sous », tout est coupé comme avant.")}</p>
        ${nombre("tampon_soc", tr("Tampon au-dessus de"), tr("% de charge"), 1)}
        ${nombre("tampon_max_w", tr("Décharge tolérée au plus"), "W", 100)}
        ${nombre("tampon_duree_min", tr("Pendant au plus"), tr("min d'affilée"), 1)}
        <h3>${tr("Équipement satisfait")}</h3>
        ${nombre("seuil_satisfait_pct", tr("Satisfait sous"), tr("% de sa puissance"), 1)}
        ${nombre("delai_satisfait_min", "pendant", tr("min (cumulus chaud, pièce à température : ne compte plus)"), 0.5)}
        ${nombre("marge_w", tr("Marge de sécurité"), "W", 50)}
        ${nombre("delai_activation_min", tr("Surplus confirmé pendant"), tr("min avant d'activer le suivant"), 0.5)}
        ${nombre("delai_desactivation_min", tr("Déficit confirmé pendant"), tr("min avant de couper le dernier"), 0.5)}
        ${nombre("intervalle_activation_min", tr("Au plus une activation toutes les"), "min", 0.5)}
        ${nombre("repos_min", tr("Repos après coupure"), "min", 0.5)}
        <label class="champ"><input type="checkbox" ${r.autoriser_absent ? "checked" : ""} data-champ="sol-reglage" data-cle="autoriser_absent"><span>${tr("Actif aussi en mode Absent (sinon Présent seul)")}</span></label>
        ${choix("entite_autorisation", tr("Seulement si cette entité est « on »"), (e) => ["switch.", "binary_sensor.", "input_boolean."].some((d) => e.startsWith(d)), tr("Optionnel. Interrupteur général : à « off », il arrête les équipements cochés « commandé par … » dans le tableau ci-dessous ; les autres continuent (ex. chauffe-eau en été)."))}
        <p class="aide">${tr("Jamais actif en mode Arrêt : les relais y sont toujours éteints.")}</p>
      </section>
    </div>`;
    const cascade = () => `<section class="carte">
      <h2>${tr("Équipements de la cascade")}</h2>
      <p class="aide">${tr("Activés un par un, par ordre de priorité, quand le surplus couvre leur puissance plus la marge ; en cas de déficit, le moins prioritaire est coupé en premier. Changez l'ordre en faisant glisser une ligne (⠿) ou avec ▲ ▼. Cochez un équipement pour l'ajouter en fin de cascade.")}</p>
      <div class="defilement"><table class="cascade"><thead><tr><th>${tr("Ordre")}</th><th>${tr("Équipement")}</th><th>${tr("Puissance")}</th><th>${tr("Effet")}</th></tr></thead><tbody>${lignes}</tbody></table></div>
      <h3>${tr("Ajouter un relais")}</h3>
      <div class="ligne"><select id="nouveau-relais" aria-label="${tr("Relais à ajouter")}">${candidats.map((e) => `<option value="${esc(e)}">${esc(this._hass.states[e].attributes.friendly_name || e)} (${esc(e)})</option>`).join("")}</select>
        <button class="petit" data-action="ajouter-relais">${tr("Ajouter")}</button></div>
    </section>`;
    const vues = {
      etat: () => this._rendreEtatSolaire(equipements, lecture),
      source,
      cascade,
      chauffe_eau: () => this._rendreChauffeEau(),
      prevision: () => `${this._rendrePrevision()}${this._rendrePrevisionCourte()}`,
    };
    const vue = vues[this._solaireVue] ? this._solaireVue : "etat";
    const barre = SOUS_ONGLETS_SOLAIRE.map(([id, libelle]) =>
      `<button class="onglet-jour ${vue === id ? "actif" : ""}" data-action="solaire-vue" data-valeur="${id}">${esc(libelle)}</button>`).join("");
    return `<nav class="onglets-jours sous-onglets" aria-label="${tr("Rubriques du surplus solaire")}">${barre}</nav>${vues[vue]()}`;
  }

  /** « En ce moment » : l'état de la cascade d'un coup d'œil, avec un lien vers chaque rubrique. */
  _rendreEtatSolaire(equipements, lecture) {
    const r = this._config.reglages.solaire;
    const lu = this._etat?.solaire || {};
    const g = this._etat?.gains_solaires;
    const pc = this._etat?.prevision_courte || {};
    const prev = this._etat?.prevision || {};
    const forcages = this._etat?.forcages || {};
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const euros = (v) => (v == null ? "—" : `${Number(v).toLocaleString(LOCALE(), { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`);
    const lien = (vue, texte) => `<button class="lien" data-action="solaire-vue" data-valeur="${vue}">${texte} →</button>`;
    const nom = (id) => equipements.find((e) => e.id === id)?.nom || id;
    const participants = equipements.filter((e) => e.s.participe);
    const etatEquipement = (e) => forcages[e.id] ? `<strong class="statut">${tr("forcé")}</strong> ${tr("jusqu'à {heure}", { heure: new Date(forcages[e.id].fin).toLocaleTimeString(LOCALE(), { hour: "2-digit", minute: "2-digit" }) })}`
      : (lu.actifs || []).includes(e.id) ? `<strong class="statut">${tr("actif")}</strong>`
      : (lu.satisfaits || []).includes(e.id) ? "satisfait (ne consomme plus)" : "en attente";
    return `<section class="carte">
      <h2>${tr("En ce moment")}</h2>
      ${!r.actif ? `<p class="message">${tr("La cascade est désactivée (Source et réglages).")}</p>` : ""}
      <div class="chiffres chiffres-stock">
        <div><strong>${lu.surplus_w == null ? "—" : `${fr(lu.surplus_w, 0)} W`}</strong><span>${tr("surplus disponible (lissé)")}</span></div>
        <div><strong>${lu.deficit_w == null ? "—" : `${fr(lu.deficit_w, 0)} W`}</strong><span>${tr("déficit (soutirage)")}</span></div>
        <div><strong>${(lu.actifs || []).length} / ${participants.length}</strong><span>${tr("équipements activés par le surplus")}</span></div>
        <div><strong>${euros(g?.jour?.solaire_eur)}</strong><span>${tr("gagnés aujourd'hui · {energie} kWh solaires utilisés", { energie: fr(g?.jour?.solaire_kwh) })}</span></div>
        <div><strong>${pc.kwh_1h == null ? "—" : `${fr(pc.kwh_1h)} · ${fr(pc.kwh_4h)} kWh`}</strong><span>${tr("production prévue dans 1 h · 4 h")}</span></div>
        <div><strong>${prev.actif && prev.surplus_kwh != null ? `${fr(prev.surplus_kwh)} kWh` : "—"}</strong><span>${tr("surplus prévu {journee}", { journee: esc(prev.journee || "") })}</span></div>
      </div>
      <p class="aide">${lecture}</p>
      ${participants.length ? `<div class="defilement"><table><thead><tr><th>${tr("Rang")}</th><th>${tr("Équipement")}</th><th>${tr("Puissance")}</th><th>${tr("État")}</th></tr></thead><tbody>
        ${participants.map((e) => `<tr><td>${e.s.rang}</td><td>${esc(e.nom)}</td><td>${fr(e.s.puissance_w, 0)} W</td><td>${etatEquipement(e)}</td></tr>`).join("")}
      </tbody></table></div>` : `<p class="aide">${tr("Aucun équipement dans la cascade.")}</p>`}
      ${lu.retour_vers ? `<p class="aide">${tr("Retour prévu vers {equipement} dès que le surplus le permet.", { equipement: esc(nom(lu.retour_vers.split("|").pop())) })}</p>` : ""}
      <div class="liens-rubriques">${lien("source", tr("Source et réglages"))}${lien("cascade", tr("Équipements"))}${lien("chauffe_eau", tr("Chauffe-eau"))}${lien("prevision", tr("Prévisions"))}</div>
    </section>`;
  }

  /**
   * Section « Chauffe-eau » (électrique ou thermodynamique) : l'utilisateur choisit
   * l'interrupteur du chauffe-eau ; durée de chauffe par jour, rattrapage décalé
   * en heures creuses, indicateur de température d'eau, cycles minimaux.
   */
  _rendreChauffeEau() {
    const c = this._config;
    const relais = c.relais.find((x) => x.quotidien?.chauffe_eau);
    const nomEntite = (e) => this._hass.states[e]?.attributes.friendly_name || e;
    const interrupteurs = Object.keys(this._hass.states).filter((e) => e.startsWith("switch.") || e.startsWith("input_boolean."))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const choixInterrupteur = `<label class="champ col"><span>${tr("Interrupteur du chauffe-eau")}</span>
      <select data-champ="chauffe-eau" data-cle="entite" aria-label="${tr("Interrupteur du chauffe-eau")}">
        <option value="">${tr("— Aucun chauffe-eau —")}</option>
        ${interrupteurs.map((e) => `<option value="${esc(e)}" ${e === relais?.entity_id ? "selected" : ""}>${esc(nomEntite(e))} (${esc(e)})</option>`).join("")}</select></label>`;
    if (!relais) {
      return `<section class="carte"><h2>${tr("Chauffe-eau")}</h2>${choixInterrupteur}
        <p class="aide">${tr("Choisissez le switch qui alimente le chauffe-eau (électrique ou thermodynamique) : il sera ajouté à la cascade solaire, avec une durée de chauffe par jour complétée en heures creuses.")}</p></section>`;
    }
    const q = relais.quotidien;
    const id = esc(relais.entity_id);
    const champ = (cle) => `data-champ="relais-quotidien" data-id="${id}" data-cle="${cle}"`;
    const nombre = (cle, libelle, unite, pas = 1, aide = "") => `<label class="champ col"><span>${libelle}</span>
      <span class="ligne gauche saisie-unite"><input type="number" step="${pas}" min="0" value="${q[cle]}" ${champ(cle)} class="court"><span>${unite}</span></span>${aide ? `<small class="aide">${aide}</small>` : ""}</label>`;
    const coche = (cle, libelle) => `<label class="champ"><input type="checkbox" ${q[cle] ? "checked" : ""} ${champ(cle)}><span>${libelle}</span></label>`;
    // Indicateur : contact sec (binary_sensor, input_boolean) ou sonde de température (°C)
    const estSonde = (e) => e.startsWith("sensor.") && (this._hass.states[e].attributes.device_class === "temperature"
      || ["°C", "°F"].includes(this._hass.states[e].attributes.unit_of_measurement));
    const indicateurs = Object.keys(this._hass.states).filter((e) => e.startsWith("binary_sensor.") || e.startsWith("input_boolean.") || estSonde(e))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const sonde = q.indicateur && q.indicateur.startsWith("sensor.");
    const heureCourte = (iso) => new Date(iso).toLocaleTimeString(LOCALE(), { hour: "2-digit", minute: "2-digit" });
    const etatIndicateur = q.indicateur ? this._hass.states[q.indicateur]?.state : null;
    const info = this._etat?.quotidien?.[relais.entity_id];
    // 0.18.3 : début et fin du rattrapage, figés pendant les heures creuses ; sinon prévus
    // pour la nuit qui vient (heures creuses Tempo à 22 h + départ différé, durée qui manque).
    const creneauTexte = (() => {
      if (!(q.duree_h > 0)) return "";
      if (info?.creneau) {
        return `<p class="aide creneau">${tr("Rattrapage de cette nuit : début")} <strong>${heureCourte(info.creneau[0])}</strong>${tr(", fin")} <strong>${heureCourte(info.creneau[1])}</strong>.</p>`;
      }
      const reste = Math.max(0, q.duree_h - (info?.heures || 0));
      if (info?.eau_chaude || reste <= 0) return `<p class="aide creneau">${info?.eau_chaude ? tr("Rattrapage : aucun cette nuit (eau chaude).") : tr("Rattrapage : aucun cette nuit (durée du jour atteinte).")}</p>`;
      const debut = new Date();
      if (debut.getHours() < 6) debut.setDate(debut.getDate() - 1);  // nuit commencée hier à 22 h
      debut.setHours(22, 0, 0, 0);
      debut.setMinutes(debut.getMinutes() + (q.decalage_hc_min || 0));
      const fin = new Date(debut.getTime() + reste * 3600000);
      return `<p class="aide creneau">${tr("Rattrapage prévu cette nuit : début")} <strong>${heureCourte(debut)}</strong>${tr(", fin")} <strong>${heureCourte(fin)}</strong> (${tr("{duree} h qui manquent à ce jour ; le soleil peut encore les réduire", { duree: reste.toLocaleString(LOCALE(), { maximumFractionDigits: 2 }) })}).</p>`;
    })();
    const etat = !info ? tr("Pas encore de mesure (enregistrez puis patientez une minute).")
      : `${q.duree_h > 0 ? tr("Aujourd'hui : <strong>{heures} h</strong> sur {duree} h en marche", { heures: info.heures.toLocaleString(LOCALE()), duree: q.duree_h.toLocaleString(LOCALE()) })
        : tr("Aujourd'hui : <strong>{heures} h</strong> en marche", { heures: info.heures.toLocaleString(LOCALE()) })}${
        info.eau_chaude ? ` — ${tr("<strong>eau chaude</strong> : chauffe-eau arrêté")}` : info.atteint ? ` — ${tr("durée atteinte")}` : ""}${
        info.rattrapage ? ` — <strong class="statut">${tr("rattrapage en heures creuses en cours")}</strong>` : ""}${
        info.creneau ? ` — ${tr("créneau de la nuit : <strong>{debut} → {fin}</strong>", { debut: heureCourte(info.creneau[0]), fin: heureCourte(info.creneau[1]) })}`
          : info.rattrapage_a_partir && !info.rattrapage ? ` — ${tr("départ différé à {heure}", { heure: heureCourte(info.rattrapage_a_partir) })}` : ""}.`;
    return `<section class="carte">
      <h2>${tr("Chauffe-eau")}</h2>
      <div class="conditions">
        <div class="cond">
          ${choixInterrupteur}
          <label class="champ col"><span>${tr("Type")}</span><select ${champ("type_chauffe_eau")}>
            <option value="electrique" ${q.type_chauffe_eau === "electrique" ? "selected" : ""}>${tr("Électrique (résistance)")}</option>
            <option value="thermodynamique" ${q.type_chauffe_eau === "thermodynamique" ? "selected" : ""}>${tr("Thermodynamique (pompe à chaleur)")}</option></select></label>
          <label class="champ col"><span>${tr("Puissance")}</span><span class="ligne gauche saisie-unite"><input type="number" step="50" min="0" value="${relais.solaire.puissance_w}" data-champ="sol-part" data-type="relais" data-id="${id}" data-cle="puissance_w" class="court"><span>W</span></span></label>
          <label class="champ"><input type="checkbox" ${relais.solaire.participe ? "checked" : ""} data-champ="sol-part" data-type="relais" data-id="${id}" data-cle="participe"><span>${tr("Utiliser le surplus solaire (place dans la cascade ci-dessus)")}</span></label>
          ${q.type_chauffe_eau === "thermodynamique" ? `${nombre("marche_min_min", tr("Marche au moins"), "min")}${nombre("arret_min_min", tr("Arrêt au moins"), "min")}
            <p class="aide">${tr("Évite les cycles courts de la pompe à chaleur (sauf en mode Arrêt).")}</p>` : ""}
        </div>
        <div class="cond">
          <span class="titre-cond">${tr("Durée de chauffe par jour")}</span>
          ${nombre("duree_h", tr("Durée de chauffe"), tr("h par jour"), 0.25, tr("0 = pas de durée imposée"))}
          <label class="champ col"><span>${tr("Journée comptée à partir de")}</span><input type="time" value="${esc(q.heure_debut_journee)}" ${champ("heure_debut_journee")} class="court-heure"></label>
          ${coche("plafonner_solaire", tr("Durée atteinte : sortir de la cascade solaire (la place revient aux autres équipements)"))}
          ${coche("complement_hc", tr("Compléter en heures creuses le temps que le solaire n'a pas rempli"))}
          ${q.complement_hc ? nombre("decalage_hc_min", tr("Départ différé"), tr("min après le début des heures creuses"), 5) : ""}
          ${q.complement_hc ? nombre("controle_min", tr("Garde-fou : contrôle toutes les"), tr("min pendant le créneau"), 1, tr("0 = aucun contrôle")) : ""}
          ${q.complement_hc ? creneauTexte : ""}
          <p class="aide">${tr("Créneau de la nuit : départ = début des heures creuses + départ différé ; fin = départ + durée de chauffe qui manque. Le départ différé évite que le chauffe-eau démarre en même temps que tous les appareils programmés au début des heures creuses. Le garde-fou vérifie pendant le créneau que le chauffe-eau est bien en marche, renvoie la commande sinon, et le note au journal.")}</p>
        </div>
        <div class="cond cond-large">
          <span class="titre-cond">${tr("Indicateur de température d'eau")}</span>
          <label class="champ col"><span>${tr("Contact sec (on / off) ou sonde de température")}</span><select ${champ("indicateur")}>
            <option value="">${tr("— Aucun —")}</option>
            ${indicateurs.map((e) => `<option value="${esc(e)}" ${e === q.indicateur ? "selected" : ""}>${esc(nomEntite(e))} (${esc(e)})</option>`).join("")}</select></label>
          ${!q.indicateur ? "" : sonde
            ? `<div class="ligne gauche">${nombre("temperature_max", tr("Eau chaude à partir de"), "°C", 0.5)}${nombre("hysteresis", tr("De nouveau à chauffer"), tr("°C en dessous"), 0.5)}</div>`
            : `<label class="champ"><span>${tr("Eau chaude quand l'indicateur est")}</span><select ${champ("indicateur_eau_chaude")}>
                <option value="on" ${q.indicateur_eau_chaude === "on" ? "selected" : ""}>${tr("on")}</option>
                <option value="off" ${q.indicateur_eau_chaude === "off" ? "selected" : ""}>${tr("off")}</option></select></label>`}
          ${q.indicateur ? `<p class="aide">${tr("Valeur actuelle :")} <strong>${esc(etatIndicateur ?? "introuvable")}${sonde && etatIndicateur && !isNaN(Number(etatIndicateur)) ? " °C" : ""}</strong></p>` : ""}
          <p class="aide">${tr("Facultatif. Quand l'eau est chaude, le chauffe-eau est arrêté (solaire et heures creuses) et sa durée du jour est tenue pour atteinte. Sans indicateur, seul le temps en marche du relais est compté.")}</p>
        </div>
        ${this._rendreForcage(relais)}
      </div>
      <p class="aide">${etat}</p>
    </section>`;
  }

  // Onglet Analyse (0.16.0) ---------------------------------------------------------------

  /** Période choisie -> dates locales [début, fin[ au format « AAAA-MM-JJTHH:MM ». */
  _periodeAnalyse() {
    const a = this._analyse;
    const jour = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const minuit = new Date(); minuit.setHours(0, 0, 0, 0);
    const moins = (n) => { const d = new Date(minuit); d.setDate(d.getDate() - n); return d; };
    if (a.periode === "perso") return a.debut && a.fin && a.fin > a.debut ? [`${a.debut}T00:00`, `${a.fin}T00:00`] : null;
    if (a.periode === "aujourdhui") { const d = new Date(minuit); d.setDate(d.getDate() + 1); return [`${jour(minuit)}T00:00`, `${jour(d)}T00:00`]; }
    const n = { hier: 1, "7j": 7, "30j": 30 }[a.periode] || 7;
    return [`${jour(moins(n))}T00:00`, `${jour(minuit)}T00:00`];
  }

  /** Lance l'analyse (calcul à la demande ; bouton animé pendant le calcul). */
  _lancerAnalyse() {
    const periode = this._periodeAnalyse();
    if (!periode) { this._message = { type: "erreur", texte: tr("Choisissez une date de début et une date de fin.") }; this._rendre(); return; }
    this._enAttente("analyser", async () => {
      try {
        this._analyse.resultat = await this._hass.callWS({ type: "chauffage_sur_mesure/analyse", debut: periode[0], fin: periode[1], reference: this._analyse.reference });
        this._analyse.evenement = null;
      } catch (e) {
        this._message = { type: "erreur", texte: tr("Analyse impossible : {erreur}", { erreur: e?.message || e }) };
      }
    });
  }

  _rendreAnalyse() {
    const a = this._analyse;
    if (!a.resultat && !this._occupe.has("analyser") && !a.lancee) { a.lancee = true; setTimeout(() => this._lancerAnalyse(), 0); }
    const r = a.resultat;
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const date = (t) => new Date(t).toLocaleDateString(LOCALE(), { day: "numeric", month: "short" });
    const fin = (t) => { const d = new Date(t); d.setMinutes(d.getMinutes() - 1); return date(d); };
    const periodes = [["aujourdhui", "Aujourd'hui"], ["hier", "Hier"], ["7j", "7 jours"], ["30j", "30 jours"], ["perso", "Dates…"]];
    const choix = `<section class="carte">
      <h2>${tr("Analyse de la consommation")}</h2>
      <p class="aide">${tr("Compare une période à sa référence et explique l'écart par ses causes, en kWh de chaleur fournie (unité stable) puis en kWh achetés et en euros. Calcul à la demande, en arrière-plan ; les 7 derniers jours sont préparés chaque nuit.")}</p>
      <div class="sous-onglets" role="tablist">${periodes.map(([v, l]) => `<button class="${a.periode === v ? "actif" : ""}" data-action="analyse-periode" data-valeur="${v}">${l}</button>`).join("")}</div>
      <div class="ligne gauche">
        ${a.periode === "perso" ? `<label class="champ col"><span>${tr("Du")}</span><input type="date" value="${esc(a.debut)}" data-champ="analyse" data-cle="debut"></label>
          <label class="champ col"><span>${tr("Au (exclu)")}</span><input type="date" value="${esc(a.fin)}" data-champ="analyse" data-cle="fin"></label>` : ""}
        <label class="champ col"><span>${tr("Comparée à")}</span><select data-champ="analyse" data-cle="reference">
          <option value="precedente" ${a.reference === "precedente" ? "selected" : ""}>${tr("la période précédente (même durée)")}</option>
          <option value="annee" ${a.reference === "annee" ? "selected" : ""}>${tr("la même période l'an passé")}</option></select></label>
        ${this._boutonAttente("analyser", tr("Analyser"), tr("Analyse en cours…"), "principal petit")}
      </div>
      ${r ? `<p class="aide">${tr("Du {debut} au {fin}, comparé au {debut_ref} – {fin_ref}.", { debut: date(r.debut), fin: fin(r.fin), debut_ref: date(r.debut_reference), fin_ref: fin(r.fin_reference) })}</p>` : ""}
    </section>`;
    if (!r) return choix;
    const A = r.etudiee, B = r.reference, d = r.decomposition;
    const ecart = (x, y, unite, n = 1) => (x == null || y == null || !y ? "" : `<small class="${x > y ? "plus" : "moins"}">${x >= y ? "+" : "−"}${fr(Math.abs(100 * (x - y) / y), 0)} % (${tr("réf.")} ${fr(y, n)} ${unite})</small>`);
    const resume = `<section class="carte">
      <h2>${tr("En résumé")}</h2>
      <div class="chiffres">
        <div><strong>${fr(A.chaleur_kwh)} kWh</strong><span>${tr("chaleur fournie")}</span>${ecart(A.chaleur_kwh, B.chaleur_kwh, "kWh")}</div>
        <div><strong>${fr(A.achat_kwh)} kWh</strong><span>${tr("énergie achetée (dont {energie} kWh de combustible)", { energie: fr(A.combustibles_kwh) })}</span>${ecart(A.achat_kwh, B.achat_kwh, "kWh")}</div>
        <div><strong>${fr(A.eur_total ?? A.eur_elec, 2)} €</strong><span>${tr("coût réel (électricité {elec} € · combustible {combustible} €)", { elec: fr(A.eur_elec, 2), combustible: fr(A.eur_combustibles ?? 0, 2) })}</span>${ecart(A.eur_total ?? A.eur_elec, B.eur_total ?? B.eur_elec, "€", 2)}</div>
        <div><strong>${fr(A.dju)}</strong><span>${tr("degrés-jours (froid à combattre)")}</span>${ecart(A.dju, B.dju, "")}</div>
        <div><strong>${fr(A.kwh_par_dju, 2)} kWh</strong><span>${tr("par degré-jour (corrigé du climat)")}</span>${ecart(A.kwh_par_dju, B.kwh_par_dju, "kWh", 2)}</div>
        <div><strong>${fr(A.t_int)} °C · ${fr(A.t_ext)} °C</strong><span>${tr("intérieur · extérieur en moyenne")}</span><small>${tr("réf.")} ${fr(B.t_int)} °C · ${fr(B.t_ext)} °C</small></div>
      </div>
      ${A.heures < 24 ? `<p class="message">${tr("Période encore courte ({heures} h de bilan) : les chiffres se stabiliseront avec les jours.", { heures: A.heures })}</p>` : ""}
    </section>`;
    const pourquoi = `<section class="carte">
      <h2>${tr("Pourquoi cet écart")}</h2>
      ${d.possible ? `<p class="aide">${tr("Avec le comportement de la référence, la période aurait demandé {reference} kWh ; elle en a demandé {etudiee} ({ecart} kWh).", { reference: fr(d.reference_kwh), etudiee: fr(d.etudiee_kwh), ecart: `${d.ecart_kwh >= 0 ? "+" : "−"}${fr(Math.abs(d.ecart_kwh))}` })}</p>
        ${this._cascadeEcart(d)}` : ""}
      <ol class="pourquoi">${r.pourquoi.map((p) => `<li><span class="effet ${p.kwh > 0.05 || (p.eur || 0) > 0 ? "plus" : p.kwh < -0.05 || (p.eur || 0) < 0 ? "moins" : ""}">${esc(p.signe || "")}</span> ${esc(p.texte)}</li>`).join("")}</ol>
    </section>`;
    // 0.16.6 : combustible recalé par les inventaires sur une partie de la période
    const corr = (r.corrections || []).map((x) => `${date(x.debut)} → ${date(x.fin)} : ${x.ecart_pct > 0 ? "+" : ""}${fr(x.ecart_pct, 0)} %`).join(" · ");
    const noteCorr = `<p class="aide">${corr ? `${tr("Combustible recalé par inventaire : {detail}.", { detail: corr })} ` : ""}${tr("Après le dernier inventaire, le combustible reste estimé au taux horaire (en général surévalué).")}</p>`;
    const jours = `${noteCorr}<section class="carte"><h2>${tr("Jour par jour")}</h2>${this._graphiqueJours(A.jours)}</section>`;
    const dp = r.deperditions;
    const deperditions = `<section class="carte">
      <h2>${tr("Déperditions de la maison")}</h2>
      ${dp.jours ? `${dp.statut !== "fiable" ? `<p class="message">${tr("En apprentissage : {jours} journée(s) mesurée(s) sur {requis} au moins, et une fourchette encore large. Les chiffres ci-dessous sont provisoires.", { jours: dp.jours, requis: dp.jours_requis ?? 10 })}</p>` : ""}
        <div class="chiffres chiffres-stock">
          <div><strong>${fr(dp.w_par_c, 0)} W/°C</strong><span>${tr("fourchette {bas} – {haut} W/°C", { bas: fr(dp.bas, 0), haut: fr(dp.haut, 0) })}</span></div>
          <div><strong>${dp.w_par_c_m2 != null ? `${fr(dp.w_par_c_m2, 2)} W/°C·m²` : "—"}</strong><span>${r.surface_m2 ? tr("pour {surface} m²", { surface: fr(r.surface_m2, 0) }) : tr("surface habitable à renseigner (Énergie › Maison et bilan)")}</span></div>
          <div><strong>${dp.jours}</strong><span>${tr("journée(s) complète(s) peu ensoleillée(s)")}${dp.jours_ecartes ? ` · ${tr("{n} écartée(s) : intérieur variant de plus de {variation} °C", { n: dp.jours_ecartes, variation: fr(dp.variation_int_max, 1) })}` : ""}</span></div>
        </div>
        <p class="aide">${dp.jours_soleil >= (dp.jours_soleil_requis ?? 5) ? tr("Soleil par les vitres : environ {valeur} kWh de chaleur gratuite par kWh produit par les panneaux ({jours} jours ensoleillés).", { valeur: fr(dp.soleil_kwh_par_kwh, 2), jours: dp.jours_soleil }) : tr("Apport du soleil par les vitres : en apprentissage ({jours} jour(s) ensoleillé(s) sur {requis}).", { jours: dp.jours_soleil || 0, requis: dp.jours_soleil_requis ?? 5 })}</p>
        <p class="aide">${tr("Puissance de chauffe nécessaire par degré d'écart avec l'extérieur, mesurée sur des journées entières peu ensoleillées (la chaleur stockée le soir est rendue la nuit : sur 24 h le bilan s'équilibre), apports internes compris (électroménager, occupants). Indicatif tant qu'il y a peu de nuits ; Ordres de grandeur : environ 1 W/°C·m² pour une maison récente bien isolée, 2 à 3 pour une maison ancienne.")}</p>`
      : `<p class="aide">${tr("Pas encore de journée complète mesurée (au moins 20 heures de bilan, peu de soleil).")}</p>`}
    </section>`;
    const rp = r.repartition;
    const repartition = rp && rp.total_kwh > 0 ? `<section class="carte">
      <h2>${tr("Chaleur par pièce")}</h2>
      <p class="aide">${rp.surface_m2 ? tr("{energie} kWh de chaleur fournie pour {surface} m², soit {ratio} kWh/m² par jour en moyenne ({total} kWh/m² sur {jours} jour(s)).", { energie: fr(rp.total_kwh), surface: fr(rp.surface_m2, 0), ratio: fr(rp.kwh_m2_jour ?? rp.kwh_m2, 2), total: fr(rp.kwh_m2, 2), jours: fr(rp.jours ?? 1, 1) }) : tr("{energie} kWh de chaleur fournie.", { energie: fr(rp.total_kwh) })} ${tr("Répartition indicative : la chaleur d'un radiateur est comptée dans sa pièce, celle du poêle partagée entre ses zones selon leurs demandes ; des pièces ouvertes l'une sur l'autre se partagent en réalité la chaleur.")}</p>
      <div class="defilement"><table><thead><tr><th>${tr("Pièce")}</th><th>${tr("Chaleur")}</th><th>${tr("Part")}</th><th>${tr("Surface")}</th><th>${tr("Par m² et par jour")}</th></tr></thead><tbody>
        ${rp.pieces.map((p) => `<tr><td>${esc(p.nom)}</td><td>${fr(p.kwh)} kWh</td><td><span class="barre-part"><span style="width:${Math.min(100, p.pct)}%"></span></span> ${fr(p.pct)} %</td><td>${p.surface_m2 ? `${fr(p.surface_m2, 0)} m²` : "—"}</td><td>${p.kwh_m2 != null ? `<span title="${tr("{valeur} kWh/m² sur la période", { valeur: fr(p.kwh_m2, 2) })}">${fr(p.kwh_m2_jour ?? p.kwh_m2, 2)} ${tr("kWh/m²/jour")}</span>` : "—"}</td></tr>`).join("")}
        ${rp.non_reparti_kwh > 0.05 ? `<tr><td><em>${tr("Non réparti")}</em></td><td>${fr(rp.non_reparti_kwh)} kWh</td><td>${fr(rp.non_reparti_pct)} %</td><td></td><td></td></tr>` : ""}
      </tbody></table></div>
      ${rp.non_reparti_pct >= 20 ? `<p class="message">${tr("{pourcentage} % de la chaleur n'est rangée dans aucune pièce : cochez les zones alimentées par le poêle et vérifiez que chaque chauffage est dans une pièce (Énergie › Maison et bilan).", { pourcentage: fr(rp.non_reparti_pct, 0) })}</p>`
        : rp.non_reparti_kwh > 0.05 ? `<p class="aide">${tr("« Non réparti » : chaleur d'un combustible sans zone cochée, ou d'un chauffage rangé dans aucune pièce (Énergie › Maison et bilan).")}</p>` : ""}
    </section>` : "";
    const performance = this._rendrePerformance(r.performance);
    const libelles = traduit({ fenetre: n_("Ouverture"), manuelle: n_("Réglage manuel"), mode: n_("Changement de mode") });
    const nomEntite = (e) => this._hass.states[e]?.attributes.friendly_name || e;
    const heure = (t) => new Date(t).toLocaleString(LOCALE(), { weekday: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    const lignes = r.evenements.map((e, i) => {
      const detail = e.type === "mode" ? `${esc(e.de)} → ${esc(e.vers)}`
        : e.type === "manuelle" ? tr("{consigne} °C au lieu de {prevue} °C", { consigne: fr(e.consigne), prevue: fr(e.prevue) })
        : `${(e.capteurs || []).map((c) => esc(nomEntite(c))).join(", ")}${e.capteurs?.length && e.t_debut != null ? " · " : ""}${e.t_debut != null ? `${fr(e.t_debut)} → ${fr(e.t_fin)} °C` : ""}${e.minutes >= 180 ? ` <span class="message-court">${tr("ouverte longtemps : capteur resté ouvert ?")}</span>` : ""}`;
      const cliquable = e.type !== "mode";
      const ouvert = a.evenement?.ev === e;
      return `<tr class="${cliquable ? "cliquable" : ""} ${ouvert ? "actif" : ""}" ${cliquable ? `data-action="analyse-evenement" data-index="${i}" tabindex="0" role="button" aria-expanded="${ouvert}"` : ""}>
        <td>${heure(e.debut)}</td><td>${libelles[e.type] || esc(e.type)}</td><td>${esc(e.piece_nom || "—")}</td>
        <td>${e.minutes != null ? `${fr(e.minutes, 0)} min` : e.fin ? "" : "en cours"}</td><td>${detail}</td>
        <td>${e.kwh === 0 && e.type === "fenetre" ? `<span class="aide" title="${tr("Ouverture de moins de 5 minutes : un passage, la pièce n'a pas le temps de refroidir")}">${tr("négligeable")}</span>` : e.kwh != null ? `${fr(e.kwh, 2)} kWh` : e.type === "fenetre" ? `<span class="aide" title="${tr("Pas de chauffe électrique mesurée pendant l'ouverture : radiateur arrêté ou pièce chauffée au poêle")}">${tr("non chiffré")}</span>` : ""}</td></tr>
        ${ouvert ? `<tr><td colspan="6">${this._graphiqueEvenement(a.evenement)}</td></tr>` : ""}`;
    }).join("");
    const evenements = `<section class="carte">
      <h2>${tr("Événements de la période")}</h2>
      <p class="aide">${tr("Une ouverture vue par plusieurs chauffages (porte d'entrée rattachée à l'entrée et au couloir) n'apparaît qu'une fois, avec toutes les pièces concernées. Cliquez une ouverture ou un réglage manuel pour voir ses courbes : température de la pièce, consigne, extérieur, puissance des chauffages. Le surcroît d'une ouverture n'est chiffré que pour les radiateurs électriques (le poêle n'a pas de mesure de puissance).")}</p>
      ${r.evenements.length ? `<div class="defilement"><table class="evenements"><thead><tr><th>${tr("Quand")}</th><th>${tr("Événement")}</th><th>${tr("Pièce")}</th><th>${tr("Durée")}</th><th>${tr("Détail")}</th><th>${tr("Surcroît")}</th></tr></thead><tbody>${lignes}</tbody></table></div>`
        : `<p class="aide">${tr("Aucun événement sur la période.")}</p>`}
    </section>`;
    return `${choix}${resume}${pourquoi}${this._rendreSimulateur()}${jours}${repartition}${performance}${deperditions}${evenements}`;
  }

  // Simulateur de coût (0.23.0) ------------------------------------------------------------

  /** Lance la simulation sur la période de l'analyse (calcul à la demande, en arrière-plan). */
  _lancerSimulation() {
    const periode = this._periodeAnalyse();
    if (!periode) { this._message = { type: "erreur", texte: tr("Choisissez une date de début et une date de fin.") }; this._rendre(); return; }
    const s = this._simulation;
    this._enAttente("simuler", async () => {
      try {
        s.resultat = await this._hass.callWS({ type: "chauffage_sur_mesure/simuler", debut: periode[0], fin: periode[1], ecart: s.ecart, piece: s.piece || "" });
      } catch (e) {
        this._message = { type: "erreur", texte: tr("Simulation impossible : {erreur}", { erreur: e?.message || e }) };
      }
    });
  }

  /** Carte du simulateur : décalage de consigne, pièce, et ce que la période aurait coûté. */
  /** Repère de performance (0.24.0) : échelle A à G, du vert au rouge, façon étiquette DPE. */
  _rendrePerformance(pf) {
    if (!pf) return "";
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const titre = `<h2>${tr("Repère de performance")}</h2>`;
    if (!pf.possible) {
      const raison = pf.raison === "surface"
        ? tr("Renseignez la surface des pièces (Énergie › Maison et bilan) pour situer la maison sur l'échelle.")
        : tr("Période trop courte ou trop douce pour une projection sur la saison ({dju} degrés-jours, il en faut au moins {min}) : choisissez au moins quelques jours de chauffe.", { dju: fr(pf.dju, 0), min: fr(pf.dju_min, 0) });
      return `<section class="carte">${titre}<p class="aide">${raison}</p></section>`;
    }
    const seuils = pf.seuils;
    const bornes = (i) => (i === 0 ? `< ${fr(seuils[0], 0)}` : i === 6 ? `≥ ${fr(seuils[5], 0)}` : `${fr(seuils[i - 1], 0)} – ${fr(seuils[i] - 1, 0)}`);
    const lignes = COULEURS_CLASSES.map((couleur, i) => {
      const lettre = "ABCDEFG"[i];
      const moi = lettre === pf.classe;
      return `<div class="classe-ligne${moi ? " classe-moi" : ""}">
        <span class="classe-barre" style="width:${34 + i * 9}%;background:${couleur};${i >= 3 && i <= 4 ? "color:#333" : ""}"><span>${bornes(i)}</span><strong>${lettre}</strong></span>
        ${moi ? `<span class="classe-repere" style="background:${couleur};${i >= 3 && i <= 4 ? "color:#333" : ""}"><strong>${fr(pf.primaire_kwh_m2, 0)}</strong> ${tr("kWh/m²/an")}</span>` : ""}
      </div>`;
    }).join("");
    return `<section class="carte">${titre}
      <div class="echelle-classes">${lignes}</div>
      <div class="chiffres chiffres-stock">
        <div><strong>${fr(pf.chaleur_kwh_m2, 0)} kWh/m²/an</strong><span>${tr("chaleur fournie, projetée sur une saison")}</span></div>
        <div><strong>${fr(pf.finale_kwh_m2, 0)} kWh/m²/an</strong><span>${tr("énergie achetée (électricité et combustibles)")}</span></div>
        <div><strong>${fr(pf.primaire_kwh_m2, 0)} kWh/m²/an</strong><span>${tr("énergie primaire : classe {classe}", { classe: pf.classe })}</span></div>
      </div>
      <p class="aide">${tr("Projection : la période choisie ({dju} degrés-jours) est ramenée à une saison normale de {saison} degrés-jours, puis divisée par la surface. Énergie primaire : électricité achetée × {elec}{auto}, combustible × {combustible}.", { dju: fr(pf.dju, 0), saison: fr(pf.dju_saison, 0), elec: fr(pf.coef_ep_elec, 1), auto: pf.coef_ep_elec_auto ? ` (${tr("valeur réglementaire du jour")})` : "", combustible: fr(pf.coef_ep_combustible, 1) })}</p>
      <p class="aide">${tr("Repère indicatif, ce n'est pas un DPE : chauffage seul (sans eau chaude ni éclairage), selon votre usage réel et non un calcul conventionnel. Plus la période est longue et froide, plus il est juste. Réglages : Énergie › Maison et bilan.")}</p>
    </section>`;
  }

  _rendreSimulateur() {
    const s = this._simulation, r = s.resultat;
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const signe = (v, d = 1, unite = "") => `${v > 0 ? "+" : v < 0 ? "−" : ""}${fr(Math.abs(v), d)}${unite ? ` ${unite}` : ""}`;
    const pieces = this._config?.bilan?.pieces || [];
    const ecarts = [-3, -2.5, -2, -1.5, -1, -0.5, 0.5, 1, 1.5, 2, 2.5, 3];
    const stocks = this._config?.stocks || [];
    const stock = (k) => stocks.find((x) => x.id === k);
    const nomStock = (k) => stock(k)?.nom || k;
    const uniteStock = (k) => ((stock(k)?.energie || "pellets") === "fuel" ? "L" : "kg");
    let resultat = "";
    if (r && !r.possible) resultat = `<p class="message">${esc(r.raison)}</p>`;
    else if (r) {
      const sim = r.simule, reel = r.reel;
      const lignesStocks = Object.entries(sim.stocks || {}).map(([k, v]) => `<div><strong>${signe(v.quantite, 1, uniteStock(k))}</strong><span>${esc(nomStock(k))} · ${signe(v.eur, 2, "€")}</span><small>${tr("réel")} ${fr(reel.stocks?.[k]?.quantite, 0)} ${uniteStock(k)}</small></div>`).join("");
      const sens = sim.eur < -0.005 ? "moins" : sim.eur > 0.005 ? "plus" : "";
      resultat = `<div class="chiffres">
          <div><strong class="${sens}">${signe(sim.eur, 2, "€")}</strong><span>${tr("sur le coût de la période")}</span><small>${tr("réel")} ${fr(reel.eur, 2)} €${r.pct != null ? ` · ${signe(r.pct, 1, "%")}` : ""}</small></div>
          <div><strong>${signe(sim.chaleur_kwh, 1, "kWh")}</strong><span>${tr("de chaleur fournie")}</span><small>${tr("réel")} ${fr(reel.chaleur_kwh, 0)} kWh</small></div>
          <div><strong>${signe(sim.achat_elec_kwh, 1, "kWh")}</strong><span>${tr("d'électricité achetée")} · ${signe(sim.eur_elec, 2, "€")}</span><small>${tr("réel")} ${fr(reel.achat_elec_kwh, 0)} kWh</small></div>
          ${lignesStocks}
        </div>
        ${r.pieces.length > 1 ? `<div class="defilement"><table><thead><tr><th>${tr("Pièce")}</th><th>${tr("Chaleur")}</th><th>${tr("Coût")}</th></tr></thead><tbody>
          ${r.pieces.map((p) => `<tr><td>${esc(p.nom)}</td><td>${signe(p.chaleur_kwh, 1, "kWh")}</td><td>${signe(p.eur, 2, "€")}</td></tr>`).join("")}</tbody></table></div>` : ""}
        <p class="aide">${tr("Déperditions retenues : {valeur} W/°C ({source}). {heures} heure(s) de la période concernée(s) par le changement.", { valeur: fr(r.deperdition_w_par_c, 0), source: r.source_deperdition === "apprentissage" ? tr("apprises sur 30 jours") : tr("mesurées sur la période"), heures: r.heures_touchees })}</p>`;
    }
    return `<section class="carte">
      <h2>${tr("Simulateur de coût")}</h2>
      <p class="aide">${tr("Et si la consigne avait été différente ? Le simulateur reprend la période ci-dessus, heure par heure, avec la consigne décalée, et recalcule la chaleur, l'énergie achetée et le coût, au prix réel de chaque énergie.")}</p>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Consigne")}</span><select data-champ="simulation" data-cle="ecart">
          ${ecarts.map((v) => `<option value="${v}" ${v === s.ecart ? "selected" : ""}>${signe(v, 1, "°C")}</option>`).join("")}</select></label>
        <label class="champ col"><span>${tr("Pièce")}</span><select data-champ="simulation" data-cle="piece">
          <option value="" ${!s.piece ? "selected" : ""}>${tr("Toute la maison")}</option>
          ${pieces.filter((p) => (p.chauffages || []).length).map((p) => `<option value="${esc(p.id)}" ${p.id === s.piece ? "selected" : ""}>${esc(p.nom || p.id)}</option>`).join("")}</select></label>
        ${this._boutonAttente("simuler", tr("Simuler"), tr("Simulation en cours…"), "principal petit")}
      </div>
      ${resultat}
      <p class="aide">${tr("Ordre de grandeur : seule une pièce tenue à sa consigne suit le décalage. Une pièce qui n'atteignait pas sa consigne ne chauffera pas plus en la montant, une pièce chauffée par ailleurs au-dessus de sa consigne ne consommera pas moins en la baissant, et un chauffage arrêté n'économise rien. La remise en température (inertie) n'est pas simulée : plus la période est longue, plus le résultat est juste.")}</p>
    </section>`;
  }

  /** Cascade (waterfall) : référence → causes → période étudiée, en kWh de chaleur. */
  _cascadeEcart(d) {
    const noms = traduit({ climat: n_("Climat"), manuel: n_("Manuels"), planning: n_("Planning"), gratuits: n_("Gratuits"), fenetres: n_("Fenêtres"), reste: n_("Non expliqué") });
    const etapes = [{ nom: tr("Référence"), total: d.reference_kwh }];
    let cumul = d.reference_kwh;
    for (const e of d.effets) { etapes.push({ nom: noms[e.cause] || e.cause, de: cumul, a: cumul + e.kwh, kwh: e.kwh }); cumul += e.kwh; }
    etapes.push({ nom: tr("Période"), total: d.etudiee_kwh });
    const valeurs = etapes.flatMap((e) => (e.total != null ? [0, e.total] : [e.de, e.a]));
    // Axe tronqué : les causes (quelques kWh) restent lisibles à côté des totaux (centaines de kWh)
    const hautMax = Math.max(...valeurs, 1), basMin = Math.min(...etapes.flatMap((e) => (e.total != null ? [e.total] : [e.de, e.a])));
    const max = hautMax + (hautMax - basMin) * 0.12 + 0.5;
    const min = Math.max(0, basMin - Math.max((hautMax - basMin) * 0.6, hautMax * 0.04, 1));
    const L = 960, Hh = 260, g = 100, bas = 34, haut = 26, larg = (L - g) / etapes.length;
    const y = (v) => haut + (Hh - haut - bas) * (1 - (v - min) / (max - min));
    const fr = (v) => Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: 1 });
    const barres = etapes.map((e, i) => {
      const x = g + i * larg + larg * 0.15, w = larg * 0.7;
      const [v1, v2] = e.total != null ? [min, e.total] : [e.de, e.a];
      const couleur = e.total != null ? "#FF8A3D" : e.kwh >= 0 ? "#E8603C" : "#3DBE7A";
      const texte = e.total != null ? fr(e.total) : `${e.kwh >= 0 ? "+" : "−"}${Math.abs(e.kwh).toLocaleString(LOCALE(), { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`;
      return `<rect x="${x.toFixed(1)}" y="${y(Math.max(v1, v2)).toFixed(1)}" width="${w.toFixed(1)}" height="${Math.max(1, Math.abs(y(v1) - y(v2))).toFixed(1)}" fill="${couleur}" rx="3"><title>${esc(e.nom)} : ${texte} kWh</title></rect>
        <text x="${(x + w / 2).toFixed(1)}" y="${(y(Math.max(v1, v2)) - 5).toFixed(1)}" text-anchor="middle" class="val">${texte}</text>
        <text x="${(x + w / 2).toFixed(1)}" y="${Hh - 10}" text-anchor="middle" class="axe">${esc(e.nom)}</text>`;
    }).join("");
    return `<svg class="graphique" viewBox="0 0 ${L} ${Hh}" role="img" aria-label="${tr("Écart de chaleur par cause, en kWh")}">
      <line x1="${g}" x2="${L}" y1="${Hh - bas}" y2="${Hh - bas}" class="zero"/>
      <text x="${g - 8}" y="${y(max) + 4}" text-anchor="end" class="axe">${fr(max)} kWh</text>
      <text x="${g - 8}" y="${Hh - bas + 4}" text-anchor="end" class="axe">${fr(min)} kWh</text>${barres}</svg>
      <p class="legende">${tr("Axe tronqué à {valeur} kWh pour rendre les causes lisibles.", { valeur: fr(min) })} <span class="pastille" style="background:#E8603C"></span> ${tr("hausse")} <span class="pastille" style="background:#3DBE7A"></span> ${tr("baisse")}</p>`;
  }

  /** Barres de chaleur par jour et courbe des degrés-jours. */
  _graphiqueJours(jours) {
    if (!jours?.length) return `<p class="aide">${tr("Pas de données sur la période.")}</p>`;
    const L = 960, Hh = 240, g = 84, d = 60, bas = 30, haut = 16;
    const maxK = Math.max(1, ...jours.map((j) => j.chaleur_kwh)), maxD = Math.max(1, ...jours.map((j) => j.dju || 0));
    const larg = (L - g - d) / jours.length;
    const yK = (v) => haut + (Hh - haut - bas) * (1 - v / maxK), yD = (v) => haut + (Hh - haut - bas) * (1 - v / maxD);
    const fr = (v, n = 1) => Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: n });
    const serre = jours.length > 14;
    const barres = jours.map((j, i) => {
      const x = g + i * larg + larg * 0.15;
      return `<rect x="${x.toFixed(1)}" y="${yK(j.chaleur_kwh).toFixed(1)}" width="${(larg * 0.7).toFixed(1)}" height="${(Hh - bas - yK(j.chaleur_kwh)).toFixed(1)}" fill="#FF8A3D" rx="2"><title>${j.j} : ${tr("{chaleur} kWh de chaleur, {dju} degrés-jours, extérieur {exterieur} °C", { chaleur: fr(j.chaleur_kwh), dju: fr(j.dju ?? 0), exterieur: fr(j.t_ext ?? 0) })}</title></rect>
        ${!serre || i % Math.ceil(jours.length / 10) === 0 ? `<text x="${(x + larg * 0.35).toFixed(1)}" y="${Hh - 10}" text-anchor="middle" class="axe">${new Date(`${j.j}T12:00:00`).toLocaleDateString(LOCALE(), { day: "numeric", month: "numeric" })}</text>` : ""}`;
    }).join("");
    const points = jours.filter((j) => j.dju != null).map((j) => `${(g + jours.indexOf(j) * larg + larg / 2).toFixed(1)},${yD(j.dju).toFixed(1)}`).join(" ");
    return `<svg class="graphique" viewBox="0 0 ${L} ${Hh}" role="img" aria-label="${tr("Chaleur par jour et degrés-jours")}">
      <text x="${g - 6}" y="${yK(maxK) + 4}" text-anchor="end" class="axe">${fr(maxK, 0)} kWh</text>
      <text x="${L - d + 6}" y="${yD(maxD) + 4}" class="axe dju">${fr(maxD, 0)} DJ</text>
      <line x1="${g}" x2="${L - d}" y1="${Hh - bas}" y2="${Hh - bas}" class="zero"/>${barres}
      <polyline points="${points}" fill="none" stroke="#5B8DEF" stroke-width="2"/></svg>
      <p class="legende"><span class="pastille" style="background:#FF8A3D"></span> ${tr("chaleur fournie (kWh)")} <span class="pastille" style="background:#5B8DEF"></span> ${tr("degrés-jours")}</p>`;
  }

  /** Courbes d'un événement : pièce, consigne, extérieur, puissance ; fenêtre ombrée. */
  _graphiqueEvenement({ ev, serie }) {
    const t0 = new Date(serie.debut).getTime(), t1 = new Date(serie.fin).getTime();
    const L = 960, Hh = 280, g = 60, d = 64, bas = 30, haut = 14;
    const x = (t) => g + (L - g - d) * (new Date(t).getTime() - t0) / (t1 - t0);
    const chauffages = Object.values(serie.chauffages || {});
    const temp = (serie.piece?.length ? serie.piece : chauffages[0] || []).filter((l) => l[1] != null);
    const consigne = (chauffages[0] || []).filter((l) => l[2] != null);
    const ext = (serie.exterieur || []).filter((l) => l[1] != null);
    const puissance = {};
    for (const lignes of chauffages) for (const l of lignes) if (l[3] != null) puissance[l[0]] = (puissance[l[0]] || 0) + l[3];
    const ts = [...temp.map((l) => l[1]), ...consigne.map((l) => l[2]), ...ext.map((l) => l[1])];
    if (!ts.length) return `<p class="aide">${tr("Pas de détail enregistré pour ce moment (détail gardé 31 jours).")}</p>`;
    const tMin = Math.floor(Math.min(...ts) - 1), tMax = Math.ceil(Math.max(...ts) + 1);
    const pMax = Math.max(500, ...Object.values(puissance));
    const yT = (v) => haut + (Hh - haut - bas) * (1 - (v - tMin) / (tMax - tMin)), yP = (v) => haut + (Hh - haut - bas) * (1 - v / pMax);
    const ligne = (pts, f) => pts.map((l) => `${x(l[0]).toFixed(1)},${f(l).toFixed(1)}`).join(" ");
    const aire = Object.entries(puissance).sort();
    const aireTxt = aire.length ? `${x(aire[0][0]).toFixed(1)},${Hh - bas} ${aire.map(([t, w]) => `${x(t).toFixed(1)},${yP(w).toFixed(1)}`).join(" ")} ${x(aire.at(-1)[0]).toFixed(1)},${Hh - bas}` : "";
    const zone = ev.fin ? `<rect x="${x(ev.debut).toFixed(1)}" y="${haut}" width="${Math.max(2, x(ev.fin) - x(ev.debut)).toFixed(1)}" height="${Hh - haut - bas}" fill="${ev.type === "fenetre" ? "#5B8DEF" : "#B48CF2"}" opacity=".15"/>` : "";
    const heures = [];
    for (let t = Math.ceil(t0 / 3600000) * 3600000; t <= t1; t += 3600000) heures.push(t);
    const fr = (v) => Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: 1 });
    return `<svg class="graphique" viewBox="0 0 ${L} ${Hh}" role="img" aria-label="${tr("Courbes de l'événement")}">
      ${zone}
      ${aireTxt ? `<polygon points="${aireTxt}" fill="#FF8A3D" opacity=".28"/>` : ""}
      ${ext.length ? `<polyline points="${ligne(ext, (l) => yT(l[1]))}" fill="none" stroke="#9AA0A6" stroke-width="1.5" stroke-dasharray="2 3"/>` : ""}
      ${consigne.length ? `<polyline points="${ligne(consigne, (l) => yT(l[2]))}" fill="none" stroke="#5B8DEF" stroke-width="2" stroke-dasharray="6 4"/>` : ""}
      ${temp.length ? `<polyline points="${ligne(temp, (l) => yT(l[1]))}" fill="none" stroke="#E8603C" stroke-width="2.2"/>` : ""}
      <line x1="${g}" x2="${L - d}" y1="${Hh - bas}" y2="${Hh - bas}" class="zero"/>
      <text x="${g - 6}" y="${yT(tMax) + 4}" text-anchor="end" class="axe">${tMax} °C</text>
      <text x="${g - 6}" y="${yT(tMin) + 4}" text-anchor="end" class="axe">${tMin} °C</text>
      <text x="${L - d + 6}" y="${yP(pMax) + 4}" class="axe">${fr(pMax / 1000)} kW</text>
      ${heures.map((t) => `<text x="${x(t).toFixed(1)}" y="${Hh - 8}" text-anchor="middle" class="axe">${new Date(t).getHours()} h</text>`).join("")}
    </svg>
    <p class="legende"><span class="pastille" style="background:#E8603C"></span> ${tr("température de la pièce")} <span class="pastille" style="background:#5B8DEF"></span> ${tr("consigne")} <span class="pastille" style="background:#9AA0A6"></span> ${tr("extérieur")} <span class="pastille" style="background:#FF8A3D"></span> ${tr("puissance électrique")} <span class="pastille" style="background:${ev.type === "fenetre" ? "#5B8DEF" : "#B48CF2"};opacity:.4"></span> ${ev.type === "fenetre" ? tr("ouverture (fenêtre, porte)") : tr("réglage manuel")}</p>`;
  }

  /** Forçage du chauffe-eau (0.14.3) : durée proposée, fin anticipée, lancer / arrêter. */
  _rendreForcage(relais) {
    const id = esc(relais.entity_id);
    const forcage = this._etat?.forcages?.[relais.entity_id];
    const heure = (t) => new Date(t).toLocaleTimeString(LOCALE(), { hour: "2-digit", minute: "2-digit" });
    const duree = relais.forcage_min ?? 60;
    const libelleDuree = duree >= 60 ? `${(duree / 60).toLocaleString(LOCALE(), { maximumFractionDigits: 2 })} h` : `${duree} min`;
    return `<div class="cond cond-large">
      <span class="titre-cond">${tr("Forçage")}</span>
      <p class="aide">${tr("Lance la chauffe tout de suite, sans attendre le surplus solaire ni les heures creuses. Pendant le forçage, la cascade ne touche pas au chauffe-eau et sa consommation est retirée du surplus des autres équipements. L'énergie est comptée à part (« Chauffe-eau forcé ») dans les coûts.")}</p>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Durée du forçage")}</span><span class="ligne gauche saisie-unite"><input type="number" step="5" min="5" max="720" value="${duree}" data-champ="relais" data-id="${id}" data-cle="forcage_min" class="court"><span>min</span></span></label>
        <label class="champ"><input type="checkbox" ${relais.forcage_fin_chaude !== false ? "checked" : ""} data-champ="relais" data-id="${id}" data-cle="forcage_fin_chaude"><span>${tr("Arrêter plus tôt quand l'eau est chaude (indicateur, ou plus de consommation sur le capteur de puissance)")}</span></label>
      </div>
      ${forcage
        ? `<p class="decision"><strong class="statut">${tr("Forçage en cours")}</strong> ${tr("jusqu'à {heure} (reste {minutes} min).", { heure: heure(forcage.fin), minutes: forcage.restant_min })}</p>
           ${this._boutonAttente("arreter-forcage", tr("Arrêter le forçage"), tr("Arrêt…"), "petit danger").replace('data-action="arreter-forcage"', `data-action="arreter-forcage" data-id="${id}"`)}`
        : `${this._boutonAttente("forcer-relais", tr("Forcer la chauffe ({duree})", { duree: libelleDuree }), tr("Démarrage…"), "principal petit").replace('data-action="forcer-relais"', `data-action="forcer-relais" data-id="${id}"`)}`}
      <small class="aide">${tr("Aussi depuis un tableau de bord ou une automatisation : interrupteur « Forçage … » de l'intégration, ou action « Forcer la chauffe » (durée au choix).")}</small>
    </div>`;
  }

  // Onglet Plannings -------------------------------------------------------------------

  /** Liste des plannings et éditeur du planning choisi. */
  _rendrePlannings() {
    const c = this._config;
    const liste = c.plannings.map((p) => {
      const jourApercu = p.jours[0];
      const utilise = c.programmes.filter((pr) => Object.values(pr.jours).includes(p.id)).map((pr) => pr.nom);
      return `<button class="element ${p.id === this._sel.planning ? "actif" : ""}" data-action="choisir-planning" data-valeur="${esc(p.id)}">
        <span class="ligne"><strong>${esc(p.nom)}</strong><small>${p.jours.map((j) => JOURS_COURTS[j]).join(" ")}</small></span>
        ${this._frise(p.plages[jourApercu])}
        <small class="aide">${utilise.length ? esc(utilise.join(" · ")) : tr("Non utilisé")}</small></button>`;
    }).join("");
    const planning = this._planning();
    return `<div class="deux-colonnes">
      <aside class="carte liste"><div class="ligne"><h2>${tr("Plannings")}</h2><button class="principal petit" data-action="nouveau-planning">${tr("+ Nouveau")}</button></div>${liste || `<p class="aide">${tr("Aucun planning.")}</p>`}</aside>
      <div class="pile">${planning ? this._rendreEditeurPlanning(planning) : `<div class="carte"><p class="aide">${tr("Créez un premier planning.")}</p></div>`}</div>
    </div>`;
  }

  /** Éditeur : nom, jours d'application, frise de la semaine, plages du jour. */
  _rendreEditeurPlanning(p) {
    const jours = JOURS_COURTS.map((nom, j) =>
      `<button class="puce ${p.jours.includes(j) ? "active" : ""}" data-action="basculer-jour" data-valeur="${j}" aria-pressed="${p.jours.includes(j)}">${nom}</button>`).join("");
    const semaine = JOURS_COURTS.map((nom, j) =>
      `<div class="semaine-ligne ${p.jours.includes(j) ? "" : "inactif"}"><span>${nom}</span>${this._frise(p.jours.includes(j) ? p.plages[j] : null, 26, true)}</div>`).join("");
    const onglets = p.jours.map((j) =>
      `<button class="onglet-jour ${j === this._sel.jour ? "actif" : ""}" data-action="choisir-jour" data-valeur="${j}">${JOURS[j]}</button>`).join("");
    const plages = p.plages[this._sel.jour] || [];
    const erreurs = erreursPlages(plages);
    const lignes = plages.map((pl, i) => {
      const fin = i + 1 < plages.length ? plages[i + 1].debut : 1439;
      return `<div class="plage">
        <div class="plage-haut"><span class="pastille" style="background:${couleurPlage(pl)}"></span>
          <span class="aide">${i === 0 ? "Fixe · " : ""}→ ${texteHeure(fin)}</span>
          ${i === 0 ? "" : `<button class="icone" data-action="supprimer-plage" data-index="${i}" aria-label="${tr("Supprimer la plage de {heure}", { heure: texteHeure(pl.debut) })}">✕</button>`}</div>
        <div class="plage-bas">
          <label><span class="sr">${tr("Heure de début")}</span><input type="time" step="60" value="${versHeure(pl.debut)}" ${i === 0 ? "disabled" : ""} data-champ="plage-heure" data-index="${i}"></label>
          <label><span class="sr">${tr("Température")}</span><input type="number" step="0.5" min="5" max="35" value="${pl.temperature}" data-champ="plage-temperature" data-index="${i}" ${pl.arret ? "disabled" : ""}></label><span class="aide">°C</span></div>
        <label class="champ arret-plage"><input type="checkbox" ${pl.arret ? "checked" : ""} data-champ="plage-arret" data-index="${i}"><span>${tr("Arrêt sur cette plage")}</span></label>
        ${erreurs[i] ? `<span class="erreur-champ">${esc(erreurs[i])}</span>` : ""}
      </div>`;
    }).join("");
    const aujourdhui = (new Date().getDay() + 6) % 7;
    const maintenant = new Date().getHours() * 60 + new Date().getMinutes();
    const grande = plages.length ? `<div class="frise-jour">${plages.map((pl, i) => {
      const finPl = i + 1 < plages.length ? plages[i + 1].debut : 1440;
      return `<div style="width:${((finPl - pl.debut) / 1440) * 100}%;background:${couleurPlage(pl)}"><strong>${textePlage(pl)}</strong><small>${texteHeure(pl.debut)}</small></div>`;
    }).join("")}${this._sel.jour === aujourdhui ? `<span class="maintenant" style="left:${(maintenant / 1440) * 100}%" title="${tr("Maintenant")}"></span>` : ""}</div>` : "";
    return `<section class="carte">
        <div class="ligne">
          <label class="champ grand"><span class="sr">${tr("Nom du planning")}</span><input value="${esc(p.nom)}" data-champ="planning-nom"></label>
          <button data-action="dupliquer-planning">${tr("Dupliquer")}</button>
          <button class="danger" data-action="supprimer-planning">${tr("Supprimer")}</button>
        </div>
        <h3>${tr("Jours d'application")}</h3><div class="puces">${jours}</div>
        <p class="aide">${tr("Dans un programme saisonnier, un jour ne peut recevoir qu'un seul planning.")}</p>
        <div class="semaine">${semaine}</div>
      </section>
      ${p.jours.length ? `<section class="carte">
        <div class="onglets-jours">${onglets}</div>
        <div class="ligne"><h2>${JOURS[this._sel.jour]}</h2><button class="lien" data-action="copier-jour">${tr("Copier vers les autres jours")}</button></div>
        ${grande}
        <div class="plages grille-plages">${lignes}<button class="ajout ajout-plage" data-action="ajouter-plage">${tr("+ Ajouter une plage")}</button></div>
        <p class="aide">${tr("Saisissez l'heure de début (pas de 1 minute) et la température. Chaque plage se termine au début de la suivante, la dernière à 23h59 ; la première commence toujours à 00h00.")}</p>
        <p class="aide"><strong>${tr("Arrêt")}</strong> ${tr(": le chauffage reçoit son action d'arrêt pendant la plage (éteint, ou hors-gel s'il est réglé ainsi), par exemple une climatisation inutile la nuit. Un réglage fait à la main sur le thermostat (marche, arrêt, température) reste appliqué jusqu'au début de la plage suivante.")}</p>
      </section>` : ""}`;
  }

  // Onglet Saisons (programmes saisonniers) ---------------------------------------------

  /** Programmes saisonniers : un planning par jour pour une saison. */
  _rendreProgrammes() {
    const c = this._config;
    const liste = c.programmes.map((p) => `<button class="element ${p.id === this._sel.programme ? "actif" : ""}" data-action="choisir-programme" data-valeur="${esc(p.id)}">
        <span class="ligne"><strong>${esc(p.nom)}</strong><small>${esc(NOMS_SAISONS[p.saison] || p.saison)}</small></span></button>`).join("");
    const p = this._programme();
    let editeur = `<div class="carte"><p class="aide">${tr("Créez un premier programme saisonnier.")}</p></div>`;
    if (p) {
      const lignes = JOURS.map((nom, j) => {
        const possibles = c.plannings.filter((pl) => pl.jours.includes(j));
        const choix = p.jours[j] || "";
        const planning = c.plannings.find((pl) => pl.id === choix);
        return `<div class="semaine-ligne"><span>${JOURS_COURTS[j]}</span>
          <select data-champ="programme-jour" data-jour="${j}">
            <option value="">${tr("— Aucun (chauffage arrêté) —")}</option>
            ${possibles.map((pl) => `<option value="${esc(pl.id)}" ${pl.id === choix ? "selected" : ""}>${esc(pl.nom)}</option>`).join("")}
          </select>${this._frise(planning?.plages[j], 20, true)}</div>`;
      }).join("");
      const manquants = JOURS.filter((_, j) => !p.jours[j]);
      editeur = `<section class="carte">
        <div class="ligne">
          <label class="champ grand"><span class="sr">${tr("Nom du programme")}</span><input value="${esc(p.nom)}" data-champ="programme-nom"></label>
          <label class="champ"><span>${tr("Saison")}</span><select data-champ="programme-saison">${SAISONS.map(([s, n]) => `<option value="${s}" ${s === p.saison ? "selected" : ""}>${n}</option>`).join("")}</select></label>
          <button data-action="dupliquer-programme">${tr("Dupliquer")}</button>
          <button class="danger" data-action="supprimer-programme">${tr("Supprimer")}</button>
        </div>
        <h3>${tr("Planning de chaque jour")}</h3>
        <div class="programme">${lignes}</div>
        ${manquants.length ? `<p class="avertissement">${tr("Jours sans planning (chauffage arrêté) : {jours}.", { jours: manquants.map(esc).join(", ") })}</p>` : ""}
        <p class="aide">${tr("Seuls les plannings qui s'appliquent à ce jour sont proposés.")}</p>
      </section>`;
    }
    return `<div class="deux-colonnes">
      <aside class="carte liste"><div class="ligne"><h2>${tr("Programmes")}</h2><button class="principal petit" data-action="nouveau-programme">${tr("+ Nouveau")}</button></div>${liste || `<p class="aide">${tr("Aucun programme.")}</p>`}</aside>
      <div class="pile">${editeur}</div></div>`;
  }

  // Onglet Modèles -----------------------------------------------------------------------

  /** Modèles : un programme et un mode HVAC par saison. */
  _rendreModeles() {
    const c = this._config;
    const liste = c.modeles.map((m) => {
      const nb = c.chauffages.filter((ch) => ch.modele_id === m.id).length;
      return `<button class="element ${m.id === this._sel.modele ? "actif" : ""}" data-action="choisir-modele" data-valeur="${esc(m.id)}">
        <span class="ligne"><strong>${esc(m.nom)}</strong><small>${nb} chauffage${nb > 1 ? "s" : ""}</small></span></button>`;
    }).join("");
    const m = this._modele();
    let editeur = `<div class="carte"><p class="aide">${tr("Créez un premier modèle.")}</p></div>`;
    if (m) {
      const lignes = SAISONS.map(([s, nom]) => {
        // Tous les programmes sont proposés : d'abord ceux créés pour cette saison,
        // puis les autres (un même programme peut servir à plusieurs saisons).
        const option = (p) => `<option value="${esc(p.id)}" ${m.programmes[s] === p.id ? "selected" : ""}>${esc(p.nom)}</option>`;
        const deSaison = c.programmes.filter((p) => p.saison === s);
        const autres = c.programmes.filter((p) => p.saison !== s);
        const groupes = [
          deSaison.length ? `<optgroup label="Programmes ${esc(nom)}">${deSaison.map(option).join("")}</optgroup>` : "",
          autres.length ? `<optgroup label="Autres programmes">${autres.map((p) => option({ ...p, nom: `${p.nom}${NOMS_SAISONS[p.saison] ? ` (${NOMS_SAISONS[p.saison]})` : ""}` })).join("")}</optgroup>` : "",
        ].join("");
        const hvac = m.modes_hvac[s] || (s === "summer" ? "cool" : "heat");
        return `<tr><th scope="row">${nom}</th>
          <td><select data-champ="modele-programme" data-saison="${s}"><option value="">${tr("— Aucun (arrêt) —")}</option>
            ${groupes}</select></td>
          <td><select data-champ="modele-hvac" data-saison="${s}">${MODES_HVAC.map(([v, n]) => `<option value="${v}" ${v === hvac ? "selected" : ""}>${n}</option>`).join("")}</select></td></tr>`;
      }).join("");
      const utilisateurs = c.chauffages.filter((ch) => ch.modele_id === m.id).map((ch) => this._nomChauffage(ch));
      editeur = `<section class="carte">
        <div class="ligne">
          <label class="champ grand"><span class="sr">${tr("Nom du modèle")}</span><input value="${esc(m.nom)}" data-champ="modele-nom"></label>
          <button data-action="dupliquer-modele">${tr("Dupliquer")}</button>
          <button class="danger" data-action="supprimer-modele">${tr("Supprimer")}</button>
        </div>
        <table><thead><tr><th>${tr("Saison")}</th><th>${tr("Programme saisonnier")}</th><th>${tr("Mode")}</th></tr></thead><tbody>${lignes}</tbody></table>
        <p class="aide">${tr("Une saison sans programme arrête les chauffages de ce modèle. Une clim réversible chauffe en mode Chauffage et climatise en mode Climatisation ; un appareil sans climatisation reste en chauffage.")}</p>
        <h3>${tr("Chauffages qui utilisent ce modèle")}</h3>
        <p>${utilisateurs.length ? utilisateurs.map(esc).join(", ") : `<span class="aide">${tr("Aucun.")}</span>`}</p>
      </section>`;
    }
    return `<div class="deux-colonnes">
      <aside class="carte liste"><div class="ligne"><h2>${tr("Modèles")}</h2><button class="principal petit" data-action="nouveau-modele">${tr("+ Nouveau")}</button></div>${liste || `<p class="aide">${tr("Aucun modèle.")}</p>`}</aside>
      <div class="pile">${editeur}</div></div>`;
  }

  // Onglet Chauffages ---------------------------------------------------------------------

  /**
   * Ce qu'il manque pour qu'un chauffage soit entièrement configuré (lot 4).
   * Liste de textes courts ; vide = rien à compléter. Un chauffage exclu de la
   * gestion n'a besoin de rien (pilotage manuel).
   */
  _manquesChauffage(ch) {
    const c = this._config;
    const manques = [];
    const existe = (e) => e && this._hass.states[e] !== undefined;
    if (!existe(ch.entity_id)) manques.push(tr("Thermostat introuvable dans Home Assistant"));
    if (ch.exclu) return manques;
    const modele = c.modeles.find((m) => m.id === ch.modele_id);
    if (!ch.modele_id) manques.push(tr("Aucun modèle affecté (onglet Chauffages, champ « Modèle »)"));
    else if (!modele) manques.push(tr("Le modèle affecté n'existe plus"));
    if (modele) {
      for (const [saison, nom] of SAISONS) {
        if ((modele.modes_hvac?.[saison] || "heat") === "off") continue;
        const programme = c.programmes.find((p) => p.id === modele.programmes?.[saison]);
        if (!programme) {
          manques.push(tr("Modèle « {modele} » : aucun programme pour la saison {saison}", { modele: modele.nom, saison: nom }));
          continue;
        }
        const jours = [0, 1, 2, 3, 4, 5, 6].filter((j) => !c.plannings.some((pl) => pl.id === programme.jours?.[String(j)]));
        if (jours.length) manques.push(tr("Programme « {programme} » : jours sans planning ({jours})", { programme: programme.nom, jours: jours.map((j) => JOURS_COURTS[j]).join(", ") }));
      }
    }
    for (const o of ch.ouvertures || []) if (!existe(o)) manques.push(tr("Capteur d'ouverture introuvable : {entite}", { entite: o }));
    if (ch.actionneur?.entity_id && !existe(ch.actionneur.entity_id)) manques.push(tr("Actionneur introuvable : {entite}", { entite: ch.actionneur.entity_id }));
    if (ch.solaire?.participe && !(Number(ch.solaire.puissance_w) > 0)) manques.push(tr("Surplus solaire : puissance non renseignée"));
    return manques;
  }

  /** Nombre de chauffages à compléter (pastille de l'onglet Chauffages). */
  _nombreACompleter() {
    return (this._config?.chauffages || []).filter((ch) => this._manquesChauffage(ch).length).length;
  }

  /** Chauffages pilotés : affectation du modèle et réglages propres. */
  _rendreChauffages() {
    const c = this._config;
    const geres = new Set(c.chauffages.map((ch) => ch.entity_id));
    const disponibles = Object.keys(this._hass.states).filter((e) => e.startsWith("climate.") && !geres.has(e)).sort();
    const element = (ch) => {
      const manques = this._manquesChauffage(ch).length;
      const statut = manques ? tr("À compléter ({n})", { n: manques }) : ch.exclu ? tr("Exclu") : !ch.zone_active ? tr("Hors service") : !ch.suit_absence ? tr("Ignore l'absence") : "";
      const a = this._hass.states[ch.entity_id]?.attributes || {};
      const point = ch.exclu ? "border:1px solid #7D8695" : `background:${a.hvac_action === "heating" ? couleur(a.temperature ?? 21) : "#5B6472"}`;
      const temperature = a.current_temperature != null ? `${String(a.current_temperature).replace(".", ",")}°` : "";
      return `<button class="element zone ${ch.entity_id === this._sel.chauffage ? "actif" : ""} ${ch.exclu ? "exclu" : ""}" data-action="choisir-chauffage" data-valeur="${esc(ch.entity_id)}">
        <span class="point" style="${point}" aria-hidden="true"></span><span class="nom-zone">${esc(this._nomChauffage(ch))}</span>
        <small>${statut ? `<span class="statut">${statut}</span>` : temperature}</small></button>`;
    };
    const groupes = new Map();
    for (const ch of c.chauffages) {
      const piece = this._piece(ch.entity_id);
      if (!groupes.has(piece)) groupes.set(piece, []);
      groupes.get(piece).push(ch);
    }
    const liste = [...groupes.entries()]
      .sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)))
      .map(([piece, chs]) => `<span class="cap">${esc(piece || tr("Sans pièce"))}</span>${chs
        .sort((a, b) => this._nomChauffage(a).localeCompare(this._nomChauffage(b))).map(element).join("")}`).join("");
    const ajout = disponibles.length ? `<div class="ligne"><select id="nouveau-chauffage" aria-label="${tr("Thermostat à ajouter")}">${disponibles.map((e) => `<option value="${esc(e)}">${esc(this._hass.states[e].attributes.friendly_name || e)}</option>`).join("")}</select>
      <button class="petit" data-action="ajouter-chauffage">${tr("Ajouter")}</button></div>` : `<p class="aide">${tr("Tous les thermostats sont déjà gérés.")}</p>`;
    const ch = this._chauffage();
    return `<div class="deux-colonnes">
      <aside class="carte liste"><h2>${tr("Chauffages gérés")}</h2>${liste || `<p class="aide">${tr("Aucun chauffage géré.")}</p>`}<h3>${tr("Ajouter un thermostat")}</h3>${ajout}</aside>
      <div class="pile">${ch ? this._rendreEditeurChauffage(ch) : `<div class="carte"><p class="aide">${tr("Ajoutez un thermostat à gérer.")}</p></div>`}</div></div>`;
  }

  /** Réglages d'un chauffage. */
  _rendreEditeurChauffage(ch) {
    completerChauffage(ch);
    const etat = this._hass.states[ch.entity_id];
    const decision = this._etat?.decisions?.[ch.entity_id];
    const a = etat?.attributes || {};
    const vivant = etat
      ? `${esc(etat.state)} · ${tr("{temperature} °C mesurés · consigne {consigne} °C", { temperature: a.current_temperature ?? "?", consigne: a.temperature ?? "—" })}${a.target_temp_step ? ` · ${tr("pas {pas} °C", { pas: a.target_temp_step })}` : ""}`
      : tr("Thermostat introuvable dans Home Assistant");
    const champ = (cle, libelle, valeur, extra = "") => `<label class="champ"><span>${libelle}</span><input type="number" step="0.5" value="${valeur ?? ""}" data-champ="chauffage" data-cle="${cle}" ${extra}> °C</label>`;
    return `<section class="carte">
        <div class="ligne"><div><h2>${esc(this._nomChauffage(ch))}</h2><p class="aide">${esc(ch.entity_id)} · ${vivant}</p></div>
          <button class="danger" data-action="retirer-chauffage">${tr("Retirer de la gestion")}</button></div>
        ${(() => {
          const manques = this._manquesChauffage(ch);
          return manques.length ? `<div class="manques"><strong class="avertissement">${tr("À compléter pour que ce chauffage soit entièrement géré :")}</strong>
            <ul>${manques.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></div>` : "";
        })()}
        ${this._rendreDecision(ch, decision)}
        <div class="grille3">
          <label class="champ col"><span>${tr("Nom d'affichage")}</span><input value="${esc(ch.nom || "")}" placeholder="${esc(a.friendly_name || "")}" data-champ="chauffage" data-cle="nom"><small class="aide">${tr("Visible seulement dans l'intégration.")}</small></label>
          <label class="champ col"><span>${tr("Modèle actif")}</span><select data-champ="chauffage" data-cle="modele_id"><option value="">${tr("— Aucun —")}</option>
            ${this._config.modeles.map((m) => `<option value="${esc(m.id)}" ${m.id === ch.modele_id ? "selected" : ""}>${esc(m.nom)}</option>`).join("")}</select></label>
          <label class="champ col"><span>${tr("Action d'arrêt")}</span><select data-champ="chauffage" data-cle="action_arret">
            <option value="off" ${ch.action_arret === "off" ? "selected" : ""}>${tr("Éteindre (off)")}</option>
            <option value="hors_gel" ${ch.action_arret === "hors_gel" ? "selected" : ""}>${tr("Hors-gel (jamais off)")}</option></select></label>
        </div>
        <div class="grille3">
          ${champ("temperature_hors_gel", tr("Température hors-gel"), ch.temperature_hors_gel, ch.action_arret === "hors_gel" ? "" : "disabled")}
          ${champ("consigne_min", tr("Consigne minimale"), ch.consigne_min)}
          ${champ("consigne_max", tr("Consigne maximale"), ch.consigne_max)}
        </div>
        <h3 data-rubrique="service">${tr("Gestion")}</h3>
        <label class="champ"><input type="checkbox" ${ch.zone_active ? "checked" : ""} data-champ="chauffage" data-cle="zone_active"><span>${tr("En service")}</span></label>
        <p class="aide">${tr("Décoché :")} <strong>${tr("arrêt forcé")}</strong>${tr(". Le chauffage reçoit son action d'arrêt (éteint ou hors-gel) quel que soit le mode, et y est remis s'il est rallumé à la main.")}</p>
        <label class="champ"><input type="checkbox" ${ch.suit_absence ? "checked" : ""} data-champ="chauffage" data-cle="suit_absence"><span>${tr("Suivre le mode Absent")}</span></label>
        <p class="aide">${tr("Décoché : quand tout le monde est absent, ce chauffage")} <strong>${tr("garde son planning")}</strong> ${tr("au lieu de passer à la consigne d'absence.")}</p>
        <label class="champ"><input type="checkbox" ${ch.exclu ? "checked" : ""} data-champ="chauffage" data-cle="exclu"><span>${tr("Exclure de la gestion")}</span></label>
        <p class="aide">${tr("Coché :")} <strong>${tr("pilotage manuel")}</strong> ${tr("depuis son propre tableau de bord. L'intégration ne lui envoie plus aucune commande, sauf l'arrêt en mode Arrêt.")}</p>
      </section>
      ${this._rendreConditions(ch, champ)}`;
  }

  /** Actionneur fil pilote et préavance d'anticipation d'un chauffage (lot 3). */
  _rendreActionneur(ch) {
    const a = ch.actionneur;
    const options = a ? this._hass.states[a.entity_id]?.attributes.options : null;
    const valeur = (cle) => options
      ? `<select data-champ="actionneur" data-cle="${cle}">${options.map((o) => `<option ${o === a[cle] ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`
      : `<input value="${esc(a[cle])}" data-champ="actionneur" data-cle="${cle}" class="court">`;
    return `<h3>${tr("Actionneur associé (fil pilote)")}</h3>
      <label class="champ col"><span>${tr("Entité")}</span><select data-champ="actionneur" data-cle="entity_id">
        ${this._optionsEntites((e) => ["select.", "input_select.", "switch.", "input_boolean."].some((d) => e.startsWith(d)), a?.entity_id || "", "— Aucun —")}</select></label>
      ${a ? `<div class="ligne gauche"><label class="champ"><span>${tr("Quand il chauffe")}</span>${valeur("valeur_marche")}</label>
        <label class="champ"><span>${tr("À l'arrêt")}</span>${valeur("valeur_arret")}</label></div>
      <label class="champ col"><span>${tr("Mettre en marche")}</span><select data-champ="actionneur" data-cle="marche">
        ${MARCHES_ACTIONNEUR.map(([v, l]) => `<option value="${v}" ${v === (a.marche || "chauffe") ? "selected" : ""}>${l}</option>`).join("")}</select></label>` : ""}
      <p class="aide">${tr("Le thermostat reçoit la consigne ; l'actionneur (module NodOn…) commande la marche réelle du radiateur.")}</p>
      <h3>${tr("Anticipation du retour")}</h3>
      <label class="champ"><span>${tr("Préchauffer")}</span><input type="number" step="5" min="0" value="${ch.preavance_min}" data-champ="chauffage" data-cle="preavance_min"> ${tr("min avant le retour prévu")}</label>
      <p class="aide">${tr("Selon l'inertie du chauffage : le planning reprend ce délai avant l'heure de retour prévue des personnes dont le retour est anticipé.")}</p>`;
  }

  /**
   * Ce que l'intégration applique en ce moment à ce chauffage. La décision est
   * calculée avec la configuration ENREGISTRÉE : on le signale si la fiche a des
   * modifications non enregistrées.
   */
  _rendreDecision(ch, decision) {
    if (!decision) return `<p class="decision">${tr("Aucune commande envoyée (chauffage exclu ou pas encore enregistré).")}</p>`;
    const enregistre = JSON.parse(this._original).chauffages?.find((x) => x.entity_id === ch.entity_id);
    const modifie = !enregistre || JSON.stringify(enregistre) !== JSON.stringify(ch);
    const heure = this._etat?.lu_a ? this._etat.lu_a.toLocaleTimeString(LOCALE(), { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
    const mode = traduit({ heat: n_("chauffe"), cool: n_("climatise"), off: n_("éteint") })[decision.hvac_mode] || decision.hvac_mode;
    return `<p class="decision">${tr("Appliqué en ce moment à")} <strong>${esc(this._nomChauffage(ch))}</strong> : <strong>${esc(mode)}${decision.consigne != null ? ` ${tr("à {consigne} °C", { consigne: Number(decision.consigne).toLocaleString(LOCALE()) })}` : ""}</strong><br>
      <small>${tr("Raison :")} ${esc(decision.raison)}${heure ? ` · ${tr("lu à {heure}", { heure })}` : ""}</small>
      ${modifie ? `<br><small class="avertissement">${tr("Vos modifications de cette fiche ne sont pas encore enregistrées : elles seront prises en compte après « Enregistrer ».")}</small>` : ""}</p>`;
  }

  /** Conditions d'activation (Tempo, température extérieure) et cycles d'un chauffage. */
  _rendreConditions(ch, champ) {
    const grille = COULEURS_TEMPO.map(([couleurT, libelle]) => `<span class="tempo-nom tempo-${couleurT}">${libelle}</span>
      ${["hc", "hp"].map((periode) => {
        const actif = ch.tempo_grille[couleurT][periode];
        return `<label class="bascule-tempo tempo-${couleurT} ${actif ? "actif" : "coupe"} ${ch.tempo_actif ? "" : "grise"}">
          <input type="checkbox" class="sr" ${actif ? "checked" : ""} ${ch.tempo_actif ? "" : "disabled"} data-champ="tempo" data-couleur="${couleurT}" data-periode="${periode}"
            aria-label="${libelle} ${periode === "hc" ? tr("heures creuses") : tr("heures pleines")}">${actif ? tr("Actif") : tr("Coupé")}</label>`;
      }).join("")}`).join("");
    const temp = SAISONS.map(([saison, nom]) => {
      const t = ch.temp_ext[saison] || { critere: "aucun" };
      const seuil = (cle, valeur) => `<input type="number" step="0.5" value="${valeur ?? ""}" data-champ="temp-ext" data-saison="${saison}" data-cle="${cle}" aria-label="${tr("Seuil")}"> °C`;
      return `<div class="plage-temp"><span class="saison">${nom}</span>
        <select data-champ="temp-ext" data-saison="${saison}" data-cle="critere">${CRITERES.map(([v, l]) => `<option value="${v}" ${v === t.critere ? "selected" : ""}>${l}</option>`).join("")}</select>
        ${t.critere === "aucun" ? "" : seuil("seuil", t.seuil)}
        ${t.critere === "entre" ? `<span>${tr("et")}</span>${seuil("seuil2", t.seuil2)}` : ""}</div>`;
    }).join("");
    const minutes = (cle, libelle) => `<label class="champ"><span>${libelle}</span><input type="number" step="1" min="0" value="${ch[cle] ?? 0}" data-champ="chauffage" data-cle="${cle}"> min</label>`;
    return `<section class="carte">
        <h3 class="titre-section">${tr("Conditions d'activation")}</h3>
        <p class="aide">${tr("Une condition non activée est toujours vraie. Si une condition activée est fausse, le chauffage reçoit son action d'arrêt (sauf en mode Arrêt, qui reste prioritaire).")}</p>
        <div class="conditions">
          <div class="cond" data-rubrique="tempo">
            <label class="champ titre-cond"><input type="checkbox" ${ch.tempo_actif ? "checked" : ""} data-champ="chauffage" data-cle="tempo_actif"><span>Tempo</span></label>
            <div class="grille-tempo"><span></span><span class="cap">${tr("Creuses")}</span><span class="cap">${tr("Pleines")}</span>${grille}</div>
            <label class="champ col"><span>${tr("Si la couleur Tempo est inconnue")}</span><select data-champ="chauffage" data-cle="tempo_secours" ${ch.tempo_actif ? "" : "disabled"}>
              <option value="" ${ch.tempo_secours == null ? "selected" : ""}>${this._config.reglages.tempo_indisponible_vrai ? tr("Comme le réglage général : chauffer") : tr("Comme le réglage général : ne pas chauffer")}</option>
              <option value="oui" ${ch.tempo_secours === true ? "selected" : ""}>${tr("Chauffer quand même")}</option>
              <option value="non" ${ch.tempo_secours === false ? "selected" : ""}>${tr("Ne pas chauffer")}</option>
            </select></label>
            <p class="aide">${tr("Couleur inconnue : le service Tempo ne répond pas (panne, coupure internet). « Chauffer quand même » évite d'avoir froid ; « Ne pas chauffer » évite de chauffer à l'électricité un jour rouge sans le savoir. Conseil : chauffer pour le chauffage principal, ne pas chauffer pour un appoint électrique.")}</p>
          </div>
          <div class="cond" data-rubrique="exterieur">
            <span class="titre-cond">${tr("Température extérieure (par saison)")}</span>
            ${temp}
            <p class="aide">${tr("Exemple : poêle en hiver « Inférieure à 15 °C » ; climatisation en été « Supérieure à 26 °C ».")}</p>
          </div>
          <div class="cond">
            <label class="champ titre-cond"><input type="checkbox" ${ch.invite ? "checked" : ""} data-champ="chauffage" data-cle="invite"><span>${tr("Mode invité")}</span></label>
            ${champ("consigne_invite", tr("Consigne (vide = générale)"), ch.consigne_invite, ch.invite ? "" : "disabled")}
          </div>
          <div class="cond">
            <span class="titre-cond">${tr("Cycles de l'appareil")}</span>
            <div class="grille-cycles">
              ${minutes("duree_demarrage", tr("Démarrage"))}
              ${minutes("duree_arret", tr("Arrêt"))}
              ${minutes("marche_min", tr("Marche min."))}
              ${minutes("arret_min", tr("Arrêt min."))}
            </div>
            <details class="aide"><summary>${tr("Comment fonctionnent les cycles ?")}</summary>
              <p>${tr("L'intégration ne lit aucun capteur du poêle : elle se fie à l'état du thermostat (allumé ou « off ») et à l'heure de son dernier changement.")}</p>
              <ul>
                <li><strong>${tr("Cycle d'arrêt")}</strong> ${tr(": après un passage à « off », aucune remise en marche n'est envoyée avant ce nombre de minutes. Si une remise en marche est demandée entre-temps, elle part automatiquement à la fin du délai.")}</li>
                <li><strong>${tr("Cycle de démarrage")}</strong> ${tr(": après une mise en marche, aucun arrêt n'est envoyé avant ce nombre de minutes ; l'arrêt part à la fin du délai.")}</li>
                <li><strong>${tr("Marche / arrêt minimal")}</strong> ${tr(": durée minimale de fonctionnement ou d'arrêt, si elle est plus longue que le cycle.")}</li>
                <li>${tr("Les changements de consigne (ex. 20 → 18 °C) ne sont jamais retardés. 0 = pas d'attente.")}</li>
              </ul>
              <p>${tr("Pendant l'attente, la décision affichée indique « En attente : cycle d'arrêt (x min) ».")}</p>
            </details>
          </div>
          <div class="cond cond-large">${this._rendreActionneur(ch)}</div>
        </div>
      </section>`;
  }

  // Onglet Énergie --------------------------------------------------------------------

  /**
   * Reprend une seule fois les réglages pellets des aides existantes (cartes
   * « Pellets : paramétrage conso. ») : stock de départ en sacs, dates, kg par
   * heure, déjà consommé, moyenne par jour. Les poêles deviennent consommateurs.
   */
  _importerPellets() {
    const st = this._hass.states;
    const nb = (e) => { const v = Number(st[e]?.state); return Number.isFinite(v) ? v : null; };
    const c = this._config;
    let stock = c.stocks.find((x) => x.energie === "pellets");
    if (!stock) { stock = stockDefaut("pellets", nouvelId("Pellets", c.stocks.map((x) => x.id))); c.stocks.push(stock); }
    const sacs = nb("input_number.poele_stock_initial_sacs");
    if (sacs !== null) stock.quantite_depart = sacs * stock.conditionnement_qte;
    if (st["input_datetime.poele_debut_saison"]?.state) stock.date_depart = st["input_datetime.poele_debut_saison"].state.slice(0, 10);
    if (st["input_datetime.poele_fin_saison"]?.state) stock.fin_saison = st["input_datetime.poele_fin_saison"].state.slice(0, 10);
    const consomme = nb("sensor.poele_consommation_hiver_kg");
    if (consomme !== null) stock.consomme_avant = consomme;
    const moyenne = nb("sensor.poele_consommation_moyenne_kg_jour");
    if (moyenne !== null) stock.moyenne_initiale = moyenne;
    // Un poêle pour plusieurs thermostats : un seul consommateur, lu sur l'état du poêle
    // s'il existe, sinon sur ses thermostats (compté une seule fois).
    const taux = nb("input_number.conso_pellets_a_heure") ?? 1.6;
    const poeles = c.chauffages.map((x) => x.entity_id).filter((e) => e.startsWith("climate.poele"));
    if (!stock.consommateurs.length) {
      if (st["sensor.etat_du_poele"]) {
        stock.consommateurs.push({ ...consommateurDefaut("sensor.etat_du_poele", "pellets", "chauffe"), nom: tr("Poêle"), taux_h: taux, etats: { chauffe: taux } });
      } else if (poeles.length) {
        stock.consommateurs.push({ ...consommateurDefaut(poeles[0], "pellets"), nom: tr("Poêle"), taux_h: taux, declencheur: "thermostats", thermostats: poeles });
      }
    }
    this._message = { type: "info", texte: tr("Valeurs des aides pellets reprises : vérifiez-les puis enregistrez. Le suivi repart du « déjà consommé » repris.") };
  }

  /** Stocks de combustible : réglages, livraisons, consommateurs et bilan. */
  _rendreEnergie() {
    const c = this._config;
    const bilans = Object.fromEntries((this._etat?.stocks || []).map((b) => [b.id, b]));
    const nomEntite = (e) => this._hass.states[e]?.attributes.friendly_name || e;
    const aidesPellets = !!this._hass.states["input_number.poele_stock_initial_sacs"];
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const date = (t) => (t ? new Date(`${t}T12:00:00`).toLocaleDateString(LOCALE()) : "—");
    const cartes = c.stocks.map((st) => {
      const id = esc(st.id);
      const unite = ENERGIES_STOCK[st.energie]?.unite || "kg";
      const cond = st.conditionnement_qte > 0 && st.conditionnement ? st.conditionnement_qte : 0;
      const nomCond = cond ? `${st.conditionnement}s` : unite;
      const enCond = (q) => (cond ? q / cond : q);
      const b = bilans[st.id];
      const champ = (cle, extra = "") => `data-champ="stock" data-id="${id}" data-cle="${cle}" ${extra}`;
      const nombre = (cle, libelle, valeur, uniteAff, conv = "", pas = 1) => `<label class="champ col"><span>${libelle}</span>
        <span class="ligne gauche saisie-unite"><input type="number" step="${pas}" min="0" value="${Math.round(valeur * 1000) / 1000}" ${champ(cle, conv ? `data-cond="${conv}"` : "")}><span>${uniteAff}</span></span></label>`;
      const chiffres = !b ? `<p class="aide">${tr("Bilan disponible après l'enregistrement.")}</p>` : `<div class="chiffres chiffres-stock">
          <div class="${b.alerte ? "alerte" : ""}"><strong>${fr(cond ? b.restant_cond : b.restant)}</strong><span>${tr("{unite} restants", { unite: nomCond })}${cond ? ` · ${fr(b.restant, 0)} ${unite}` : ""}</span></div>
          <div><strong>${b.autonomie_jours ?? "—"}</strong><span>${tr("jours d'autonomie")}${b.date_epuisement ? ` · ${tr("vide le {date}", { date: date(b.date_epuisement) })}` : ""}</span></div>
          <div><strong>${fr(cond ? b.a_commander_cond : b.a_commander, cond ? 0 : 1)}</strong><span>${tr("{unite} à commander", { unite: nomCond })}${b.jours_fin_saison != null ? ` · ${tr("{jours} j avant la fin de saison", { jours: b.jours_fin_saison })}` : ""}</span></div>
          <div><strong>${fr(b.consomme_jour, 1)}</strong><span>${tr("{unite} aujourd'hui · moyenne {moyenne} {unite}/j", { unite, moyenne: fr(b.moyenne_jour, 1) })}${b.moyenne_estimee ? ` (${tr("initiale")})` : ""}</span></div>
          <div><strong>${b.cout_saison == null ? "—" : `${fr(b.cout_saison, 0)} €`}</strong><span>${tr("coût de la saison · {quantite} {unite} consommés", { quantite: fr(b.consomme_saison, 0), unite })}</span></div>
        </div>${b.alerte ? `<p class="message erreur">${tr("Stock bas : {quantite} {unite} restants.", { quantite: fr(cond ? b.restant_cond : b.restant), unite: nomCond })}</p>` : ""}`;
      const livraisons = st.livraisons.map((l, i) => `<tr>
          <td><input type="date" value="${esc(l.date)}" data-champ="stock-livraison" data-id="${id}" data-index="${i}" data-cle="date" aria-label="${tr("Date de livraison")}"></td>
          <td><input type="number" step="1" min="0" value="${Math.round(enCond(l.quantite) * 100) / 100}" data-champ="stock-livraison" data-id="${id}" data-index="${i}" data-cle="quantite" aria-label="${tr("Quantité livrée")}" class="court"> ${nomCond}</td>
          <td><input type="number" step="0.01" min="0" value="${l.prix_total}" data-champ="stock-livraison" data-id="${id}" data-index="${i}" data-cle="prix_total" aria-label="${tr("Prix total")}" class="court"> €</td>
          <td><button class="icone" data-action="retirer-livraison" data-valeur="${id}|${i}" aria-label="${tr("Retirer la livraison")}">✕</button></td></tr>`).join("");
      // 0.16.6 : inventaires (stock compté) et écart avec l'estimation de la période écoulée
      const periodes = Object.fromEntries((b?.inventaires || []).map((p) => [p.fin, p]));
      const inventaires = st.inventaires.map((inv, i) => {
        const p = periodes[inv.date];
        const ecart = p?.ecart_pct == null ? "—"
          : `${tr("estimé {estime} {unite}, réel {reel}", { estime: fr(enCond(p.estime), 1), unite: nomCond, reel: fr(enCond(p.reel), 1) })} : <strong>${p.ecart_pct > 0 ? "+" : ""}${fr(p.ecart_pct, 0)} %</strong>`;
        return `<tr>
          <td><input type="date" value="${esc(inv.date)}" data-champ="stock-inventaire" data-id="${id}" data-index="${i}" data-cle="date" aria-label="${tr("Date de l'inventaire")}"></td>
          <td><input type="number" step="0.5" min="0" value="${Math.round(enCond(inv.quantite) * 100) / 100}" data-champ="stock-inventaire" data-id="${id}" data-index="${i}" data-cle="quantite" aria-label="${tr("Stock compté")}" class="court"> ${nomCond}</td>
          <td>${p ? `${date(p.debut)} → ${date(p.fin)} · ${ecart}` : `<span class="aide">${tr("après l'enregistrement")}</span>`}</td>
          <td><button class="icone" data-action="retirer-inventaire" data-valeur="${id}|${i}" aria-label="${tr("Retirer l'inventaire")}">✕</button></td></tr>`;
      }).join("");
      const sources = (filtre) => Object.keys(this._hass.states).filter(filtre).sort((a, x) => nomEntite(a).localeCompare(nomEntite(x), "fr"));
      const options = (liste, actuelle, vide) => `<option value="">${vide}</option>${liste.map((e) => `<option value="${esc(e)}" ${e === actuelle ? "selected" : ""}>${esc(nomEntite(e))} (${esc(e)})</option>`).join("")}`;
      const declencheurs = sources((e) => ["switch.", "binary_sensor.", "input_boolean."].some((d) => e.startsWith(d)) || (e.startsWith("sensor.") && ["W", "kW"].includes(this._hass.states[e].attributes.unit_of_measurement)));
      const compteurs = sources((e) => e.startsWith("sensor.") && ["kg", "L", "l", "m³", "kWh"].includes(this._hass.states[e].attributes.unit_of_measurement));
      const thermostats = sources((e) => e.startsWith("climate."));
      const nbThermostatSeul = st.consommateurs.filter((k) => k.mode === "taux" && k.declencheur === "thermostat").length;
      const consos = st.consommateurs.map((k, i) => {
        const ch = (cle, extra = "") => `data-champ="stock-conso" data-id="${id}" data-index="${i}" data-cle="${cle}" ${extra}`;
        const etats = Object.entries(k.etats || {});
        const etatActuel = this._hass.states[k.entity_id]?.state;
        let reglages = "";
        if (k.mode === "compteur") {
          reglages = `<label class="champ col"><span>${tr("Compteur ({unite})", { unite })}</span><select ${ch("compteur")}>${options(compteurs, k.compteur, tr("— Choisir —"))}</select></label>`;
        } else {
          const taux = `<label class="champ col"><span>${tr("Consommation")}</span><span class="ligne gauche saisie-unite"><input type="number" step="0.1" min="0" value="${k.taux_h}" ${ch("taux_h")}><span>${tr("{unite} par heure de fonctionnement", { unite })}</span></span></label>`;
          const declencheur = `<label class="champ col"><span>${tr("En fonctionnement quand")}</span><select ${ch("declencheur")}>
            ${DECLENCHEURS_CONSO.map(([v, l]) => `<option value="${v}" ${k.declencheur === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>`;
          if (k.declencheur === "etat") {
            reglages = `${declencheur}
              <p class="aide">${tr("Capteur :")} <strong>${esc(nomEntite(k.entity_id))}</strong> — ${tr("état actuel « {etat} ». Un état non listé ne consomme rien.", { etat: esc(etatActuel ?? tr("introuvable")) })}</p>
              <table class="langages"><thead><tr><th>${tr("État de fonctionnement")}</th><th>${tr("Consommation")}</th><th></th></tr></thead><tbody>
              ${etats.map(([e, t], j) => `<tr><td><input value="${esc(e)}" ${ch("etat-nom", `data-ligne="${j}"`)} aria-label="${tr("État")}"></td>
                <td><span class="ligne gauche saisie-unite"><input type="number" step="0.1" min="0" value="${t}" ${ch("etat-taux", `data-ligne="${j}"`)} aria-label="${esc(tr("Consommation de l'état {etat}", { etat: e }))}"><span>${unite}/h</span></span></td>
                <td><button class="icone" data-action="retirer-etat-conso" data-valeur="${id}|${i}|${j}" aria-label="${esc(tr("Retirer l'état {etat}", { etat: e }))}">✕</button></td></tr>`).join("")}
              </tbody></table>
              <button class="petit" data-action="ajouter-etat-conso" data-valeur="${id}|${i}">${tr("+ État")}</button>`;
          } else if (k.declencheur === "thermostats") {
            reglages = `${taux}${declencheur}
              <div class="coches-thermostats">${thermostats.map((t) => `<label class="champ"><input type="checkbox" ${(k.thermostats || []).includes(t) ? "checked" : ""} ${ch("thermostat", `data-thermostat="${esc(t)}"`)}><span>${esc(nomEntite(t))}</span></label>`).join("")}</div>
              <p class="aide">${tr("Compté une seule fois quand au moins un des thermostats cochés est en chauffe.")}</p>`;
          } else if (k.declencheur === "entite") {
            reglages = `${taux}${declencheur}<label class="champ col"><span>${tr("Entité")}</span><select ${ch("entite")}>${options(declencheurs, k.entite, "— Choisir —")}</select></label>
              ${k.entite?.startsWith("sensor.") ? `<label class="champ col"><span>${tr("En marche au-dessus de")}</span><span class="ligne gauche saisie-unite"><input type="number" step="10" min="0" value="${k.seuil_w}" ${ch("seuil_w")}><span>W</span></span></label>` : ""}`;
          } else {
            reglages = `${taux}${declencheur}`;
          }
        }
        return `<div class="cond">
          <div class="ligne"><span class="titre-cond">${esc(k.nom || nomEntite(k.entity_id))}</span><small class="aide">${esc(k.entity_id)}</small>
            <button class="icone" data-action="retirer-consommateur" data-valeur="${id}|${i}" aria-label="${esc(tr("Retirer {nom}", { nom: k.nom || nomEntite(k.entity_id) }))}">✕</button></div>
          <label class="champ col"><span>${tr("Nom de l'appareil")}</span><input value="${esc(k.nom || "")}" placeholder="${esc(nomEntite(k.entity_id))}" ${ch("nom")}></label>
          <label class="champ col"><span>${tr("Mesure")}</span><select ${ch("mode")}>
            <option value="taux" ${k.mode === "taux" ? "selected" : ""}>${tr("Taux horaire × temps de fonctionnement")}</option>
            <option value="compteur" ${k.mode === "compteur" ? "selected" : ""}>${tr("Compteur existant (cumulé)")}</option></select></label>
          ${reglages}
        </div>`;
      }).join("");
      const avertissement = nbThermostatSeul > 1
        ? `<p class="message erreur">${tr("{n} consommateurs comptent chacun leur thermostat : si ces thermostats commandent le même appareil (un poêle pour plusieurs zones), sa consommation est comptée plusieurs fois. Gardez un seul consommateur, avec « l'état d'un capteur » ou « l'un de plusieurs thermostats ».", { n: nbThermostatSeul })}</p>` : "";
      const libres = Object.keys(this._hass.states).filter((e) => ["climate.", "switch.", "sensor.", "binary_sensor.", "input_boolean."].some((d) => e.startsWith(d)) && !st.consommateurs.some((k) => k.entity_id === e))
        .sort((a, x) => nomEntite(a).localeCompare(nomEntite(x), "fr"));
      return `<section class="carte">
        <div class="ligne"><h2>${esc(st.nom)}</h2><button class="danger petit" data-action="supprimer-stock" data-valeur="${id}">${tr("Supprimer le stock")}</button></div>
        ${chiffres}
        <div class="conditions">
          <div class="cond">
            <span class="titre-cond">${tr("Stock")}</span>
            <label class="champ col"><span>${tr("Nom")}</span><input value="${esc(st.nom)}" ${champ("nom")}></label>
            <label class="champ col"><span>${tr("Énergie")}</span><select ${champ("energie")}>
              ${Object.entries(ENERGIES_STOCK).map(([v, e]) => `<option value="${v}" ${v === st.energie ? "selected" : ""}>${e.nom} (${e.unite})</option>`).join("")}</select></label>
            <div class="ligne gauche"><label class="champ col"><span>${tr("Conditionnement")}</span><input value="${esc(st.conditionnement)}" ${champ("conditionnement")} placeholder="${tr("sac")}" class="court"></label>
              ${nombre("conditionnement_qte", tr("Contenance"), st.conditionnement_qte, tr("{unite} (0 = aucun)", { unite }), "", 0.5)}</div>
            ${nombre("quantite_depart", tr("Stock de départ"), enCond(st.quantite_depart), nomCond, "quantite")}
            <label class="champ col"><span>${tr("Date du stock de départ / début de saison")}</span><input type="date" value="${esc(st.date_depart)}" ${champ("date_depart")}></label>
            <label class="champ col"><span>${tr("Fin de saison")}</span><input type="date" value="${esc(st.fin_saison)}" ${champ("fin_saison")}></label>
          </div>
          <div class="cond">
            <span class="titre-cond">${tr("Suivi et prix")}</span>
            ${nombre("consomme_avant", tr("Déjà consommé depuis le départ (reprise)"), st.consomme_avant, unite, "", 0.1)}
            ${nombre("moyenne_initiale", tr("Consommation moyenne de départ"), st.moyenne_initiale, tr("{unite} par jour", { unite }), "", 0.1)}
            <p class="aide">${tr("Utilisée tant qu'il y a moins de 3 jours complets mesurés.")}</p>
            ${nombre("seuil_alerte", tr("Alerte stock bas à"), enCond(st.seuil_alerte), nomCond, "quantite")}
            ${nombre("prix_unitaire", tr("Prix"), cond ? st.prix_unitaire * cond : st.prix_unitaire, tr("€ par {unite}", { unite: cond ? st.conditionnement : unite }), cond ? "prix" : "", 0.01)}
          </div>
          <div class="cond cond-large">
            <div class="ligne"><span class="titre-cond">${tr("Livraisons")}</span><button class="petit" data-action="ajouter-livraison" data-valeur="${id}">${tr("+ Livraison")}</button></div>
            ${livraisons ? `<table class="langages"><thead><tr><th>${tr("Date")}</th><th>${tr("Quantité")}</th><th>${tr("Prix total")}</th><th></th></tr></thead><tbody>${livraisons}</tbody></table>` : `<p class="aide">${tr("Aucune livraison depuis le stock de départ.")}</p>`}
          </div>
          <div class="cond cond-large">
            <div class="ligne"><span class="titre-cond">${tr("Inventaires (stock compté)")}</span><button class="petit" data-action="ajouter-inventaire" data-valeur="${id}">${tr("+ Inventaire")}</button></div>
            ${inventaires ? `<table class="langages"><thead><tr><th>${tr("Date")}</th><th>${tr("Stock compté")}</th><th>${tr("Période écoulée")}</th><th></th></tr></thead><tbody>${inventaires}</tbody></table>` : ""}
            <p class="aide">${tr("Comptez le stock restant (par exemple chaque mois, toujours juste après le remplissage du réservoir) : le restant repart de ce chiffre. L'écart avec l'estimation corrige les kWh de combustible de la période écoulée dans l'onglet Analyse ; le comptage en direct (taux horaire) n'est pas modifié.")}</p>
          </div>
        </div>
        <h3>${tr("Consommateurs")}</h3>
        <p class="aide">${tr("Un consommateur par")} <strong>${tr("appareil")}</strong> ${tr("(un poêle, une chaudière), même s'il chauffe plusieurs zones. Choisissez son capteur d'état (ex. état du poêle), son thermostat, l'un de plusieurs thermostats, une entité ou un compteur cumulé.")}</p>
        ${avertissement}
        <div class="conditions">${consos || `<p class="aide">${tr("Aucun consommateur.")}</p>`}</div>
        <div class="ligne"><select id="nouveau-conso-${id}" aria-label="${tr("Appareil à ajouter : capteur d'état, thermostat, entité")}">${libres.map((e) => `<option value="${esc(e)}">${esc(nomEntite(e))} (${esc(e)})</option>`).join("")}</select>
          <button class="petit" data-action="ajouter-consommateur" data-valeur="${id}">${tr("Ajouter")}</button></div>
      </section>`;
    }).join("");
    const stocks = `<section class="carte">
        <h2>${tr("Stocks de combustible")}</h2>
        <p class="aide">${tr("Stocks de combustible (pellets, fuel). Consommation estimée par appareil, stock restant, autonomie, quantité à commander pour finir la saison et coût. Chaque stock crée des capteurs Home Assistant (restant, autonomie, à commander, consommation du jour, coût de la saison).")}</p>
        <div class="ligne gauche">
          <button class="petit" data-action="ajouter-stock" data-valeur="pellets">${tr("+ Stock de pellets")}</button>
          <button class="petit" data-action="ajouter-stock" data-valeur="fuel">${tr("+ Stock de fuel")}</button>
          ${aidesPellets ? `<button class="petit" data-action="importer-pellets">${tr("Reprendre mes réglages pellets actuels")}</button>` : ""}
        </div>
      </section>${cartes}`;
    const vues = {
      synthese: () => this._rendreSyntheseEnergie(),
      solaire: () => this._rendreGainsSolaires(),
      electrique: () => this._rendreChauffagesElectriques(),
      stocks: () => stocks,
      prix: () => this._rendrePrixElectricite(),
      bilan: () => this._rendreBilanMaison(),
    };
    const vue = vues[this._energieVue] ? this._energieVue : "synthese";
    const barre = SOUS_ONGLETS_ENERGIE.map(([id, libelle]) =>
      `<button class="onglet-jour ${vue === id ? "actif" : ""}" data-action="energie-vue" data-valeur="${id}">${esc(libelle)}</button>`).join("");
    return `<nav class="onglets-jours sous-onglets" aria-label="${tr("Rubriques de l'énergie")}">${barre}</nav>${vues[vue]()}`;
  }

  /** Synthèse de l'énergie : chiffres clés de chaque rubrique, avec un lien vers son détail. */
  _rendreSyntheseEnergie() {
    const g = this._etat?.gains_solaires;
    const euros = (v) => (v == null ? "—" : `${Number(v).toLocaleString(LOCALE(), { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`);
    const nombre = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const lien = (vue, texte) => `<button class="lien" data-action="energie-vue" data-valeur="${vue}">${texte} →</button>`;
    const stocks = (this._etat?.stocks || []).map((b) => {
      const st = this._config.stocks.find((x) => x.id === b.id);
      const cond = st?.conditionnement_qte > 0 && st.conditionnement ? `${st.conditionnement}s` : (ENERGIES_STOCK[st?.energie]?.unite || "kg");
      return `<div class="${b.alerte ? "alerte" : ""}"><strong>${nombre(st?.conditionnement_qte > 0 ? b.restant_cond : b.restant, 0)} ${esc(cond)}</strong>
        <span>${tr("{nom} restants · {jours} jours d'autonomie · {cout} sur la saison", { nom: esc(b.nom || st?.nom || b.id), jours: b.autonomie_jours ?? "—", cout: euros(b.cout_saison) })}</span></div>`;
    }).join("");
    const prix = g?.prix_kwh != null ? `${Number(g.prix_kwh).toLocaleString(LOCALE(), { minimumFractionDigits: 4, maximumFractionDigits: 4 })} €/kWh` : "—";
    return `<section class="carte">
      <h2>${tr("Synthèse")}</h2>
      <p class="aide">${tr("Les chiffres clés de l'énergie. Chaque rubrique se règle dans son onglet ; l'historique des coûts est sur la carte « Coûts » du tableau de bord.")}</p>
      <div class="chiffres chiffres-stock">
        <div><strong>${euros(g?.jour?.solaire_eur)}</strong><span>${tr("gagnés par le surplus solaire aujourd'hui · {montant} ce mois-ci", { montant: euros(g?.mois?.solaire_eur) })}</span></div>
        <div><strong>${g?.couverture_chauffe_eau == null ? "—" : `${g.couverture_chauffe_eau} %`}</strong><span>${tr("du chauffe-eau couvert par le solaire ce mois-ci")}</span></div>
        <div><strong>${euros(g?.mois?.hc_eur)}</strong><span>${tr("de rattrapage du chauffe-eau en heures creuses ce mois-ci")}</span></div>
        <div><strong>${euros(g?.mois?.chauffage_eur)}</strong><span>${tr("de chauffages électriques ce mois-ci · {energie} kWh", { energie: nombre(g?.mois?.chauffage_kwh) })}</span></div>
        <div><strong>${prix}</strong><span>${tr("prix du kWh en ce moment")}</span></div>
      </div>
      <div class="liens-rubriques">${lien("solaire", tr("Gains solaires"))}${lien("electrique", tr("Chauffages électriques"))}${lien("stocks", tr("Stocks"))}${lien("prix", tr("Prix de l'électricité"))}</div>
    </section>
    ${stocks ? `<section class="carte"><h2>${tr("Combustibles")}</h2><div class="chiffres chiffres-stock">${stocks}</div>
      <div class="liens-rubriques">${lien("stocks", tr("Détail des stocks"))}</div></section>` : ""}`;
  }

  /**
   * Gains du surplus solaire : prix du kWh (capteur, grille Tempo, prix de base),
   * mesure par équipement de la cascade, bilan du jour, du mois et de l'année.
   */
  _rendreGainsSolaires() {
    const c = this._config;
    const g = this._etat?.gains_solaires;
    const fr = (v, d = 2) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { minimumFractionDigits: d, maximumFractionDigits: d }));
    const nomEntite = (x) => this._hass.states[x]?.attributes.friendly_name || x;
    const capteursPuissance = Object.keys(this._hass.states).filter((x) => x.startsWith("sensor.") && ["W", "kW"].includes(this._hass.states[x].attributes.unit_of_measurement))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const participants = [
      ...c.chauffages.filter((x) => x.solaire?.participe).map((x) => ({ type: "chauffage", id: x.entity_id, nom: this._nomChauffage(x), s: x.solaire })),
      ...c.relais.filter((x) => x.solaire?.participe).map((x) => ({ type: "relais", id: x.entity_id, nom: x.nom || nomEntite(x.entity_id), s: x.solaire })),
    ];
    const mesures = participants.map((p) => `<tr><td>${esc(p.nom)}</td><td>
      <select data-champ="sol-part" data-type="${p.type}" data-id="${esc(p.id)}" data-cle="entite_puissance" aria-label="${esc(tr("Mesure de {nom}", { nom: p.nom }))}">
        <option value="">${tr("— Puissance déclarée ({puissance} W), quand il chauffe —", { puissance: Math.round(p.s.puissance_w) })}</option>
        ${capteursPuissance.map((x) => `<option value="${esc(x)}" ${x === p.s.entite_puissance ? "selected" : ""}>${esc(nomEntite(x))} (${esc(x)})</option>`).join("")}</select></td></tr>`).join("");
    const periode = (cle, titre) => {
      const b = g?.[cle];
      return `<div><strong>${b ? `${fr(b.solaire_eur)} €` : "—"}</strong><span>${titre} · ${tr("{energie} kWh solaires", { energie: b ? fr(b.solaire_kwh, 1) : "—" })}${b?.hc_kwh ? ` · ${tr("rattrapage HC {montant} € ({energie} kWh)", { montant: fr(b.hc_eur), energie: fr(b.hc_kwh, 1) })}` : ""}</span></div>`;
    };
    const details = (g?.mois?.solaire_equipements || []).map((x) => `<tr><td>${esc(x.nom)}</td><td>${fr(x.kwh, 1)} kWh</td><td>${fr(x.eur)} €</td></tr>`).join("");
    return `<section class="carte">
      <h2>${tr("Gains du surplus solaire")}</h2>
      <p class="aide">${tr("Énergie utilisée par les équipements que la cascade active, seulement quand ils chauffent vraiment, valorisée au prix du kWh du moment (électricité réseau évitée sur le moment). Le rattrapage du chauffe-eau en heures creuses est compté à part, comme un coût. Le prix du kWh se règle dans « Prix de l'électricité ».")}</p>
      <div class="chiffres chiffres-stock">
        ${periode("jour", tr("aujourd'hui"))}${periode("mois", tr("ce mois-ci"))}${periode("annee", tr("cette année"))}
        <div><strong>${g?.couverture_chauffe_eau == null ? "—" : `${g.couverture_chauffe_eau} %`}</strong><span>${tr("du chauffe-eau couvert par le solaire ce mois-ci")}</span></div>
      </div>
      ${details ? `<table class="langages"><thead><tr><th>${tr("Équipement (ce mois-ci)")}</th><th>${tr("Énergie solaire")}</th><th>${tr("Gain")}</th></tr></thead><tbody>${details}</tbody></table>` : ""}
      <div class="conditions">
        <div class="cond">
          <span class="titre-cond">${tr("Mesure par équipement")}</span>
          ${participants.length ? `<table class="langages"><tbody>${mesures}</tbody></table>` : `<p class="aide">${tr("Aucun équipement dans la cascade solaire.")}</p>`}
          <p class="aide">${tr("Un capteur de puissance (prise, compteur) donne la consommation réelle ; sinon, la puissance déclarée dans la cascade est comptée pendant que l'équipement chauffe (thermostat en chauffe ; chauffe-eau en marche et eau pas encore chaude).")}</p>
        </div>
      </div>
    </section>`;
  }

  /** Prix de l'électricité : capteur de prix ou grille Tempo, prix de base. */
  _rendrePrixElectricite() {
    const e = this._config.electricite;
    const nomEntite = (x) => this._hass.states[x]?.attributes.friendly_name || x;
    const capteursPrix = Object.keys(this._hass.states).filter((x) => x.startsWith("sensor.") && /\/\s*kWh$/i.test(this._hass.states[x].attributes.unit_of_measurement || ""))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const couleurs = [["bleu", "Bleu", "tempo-bleu"], ["blanc", "Blanc", "tempo-blanc"], ["rouge", "Rouge", "tempo-rouge"]];
    // 0.18.0 : capteurs de puissance pour l'origine de l'électricité
    const puissances = Object.keys(this._hass.states).filter((x) => x.startsWith("sensor.") && ["W", "kW"].includes(this._hass.states[x].attributes.unit_of_measurement))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const choixPuissance = (cle, libelle) => `<label class="champ col"><span>${libelle}</span><select data-champ="electricite" data-cle="${cle}">
      <option value="">${tr("— Aucun —")}</option>${puissances.map((x) => `<option value="${esc(x)}" ${x === e[cle] ? "selected" : ""}>${esc(nomEntite(x))} (${esc(x)})</option>`).join("")}</select></label>`;
    const o = this._etat?.origine;
    const pct = (v) => `${Math.round((v || 0) * 100)} %`;
    const eur = (v) => v == null ? "—" : `${Number(v).toLocaleString(LOCALE(), { minimumFractionDigits: 4, maximumFractionDigits: 4 })} €/kWh`;
    const origine = o?.actif ? `<p class="aide">${tr("En ce moment : solaire")} <strong>${pct(o.parts.solaire)}</strong>${tr(", batterie")} <strong>${pct(o.parts.batterie)}</strong>${tr(", réseau")} <strong>${pct(o.parts.reseau)}</strong> ${tr("· prix réel")} <strong>${eur(o.prix_reel)}</strong> (${tr("réseau {reseau}, batterie {batterie}, {stock} kWh suivis en batterie", { reseau: eur(o.prix_reseau), batterie: eur(o.prix_batterie), stock: Number(o.stock_kwh).toLocaleString(LOCALE()) })}).</p>` : "";
    const grille = couleurs.map(([k, l, cl]) => `<span class="tempo-nom ${cl}">${l}</span>
      ${["hc", "hp"].map((p) => `<span class="ligne gauche saisie-unite"><input type="number" step="0.0001" min="0" value="${e.tarifs[k][p] || ""}" placeholder="0" data-champ="electricite" data-couleur="${k}" data-periode="${p}" aria-label="${esc(p === "hc" ? tr("Prix {couleur} heures creuses", { couleur: l }) : tr("Prix {couleur} heures pleines", { couleur: l }))}"><span>€/kWh</span></span>`).join("")}`).join("");
    const g = this._etat?.gains_solaires;
    const prix = g?.prix_kwh != null ? ` ${tr("Prix en ce moment : <strong>{prix} €/kWh</strong>.", { prix: Number(g.prix_kwh).toLocaleString(LOCALE(), { minimumFractionDigits: 4, maximumFractionDigits: 4 }) })}` : "";
    return `<section class="carte">
      <h2>${tr("Prix de l'électricité")}</h2>
      <p class="aide">${tr("Prix utilisé pour valoriser les gains du surplus solaire, le rattrapage du chauffe-eau en heures creuses et le coût des chauffages électriques.")}${prix}</p>
      <div class="conditions">
        <div class="cond">
          <span class="titre-cond">${tr("Prix du kWh")}</span>
          <label class="champ col"><span>${tr("Capteur de prix (facultatif, prioritaire)")}</span><select data-champ="electricite" data-cle="entite_prix">
            <option value="">${tr("— Aucun : grille Tempo ci-dessous —")}</option>
            ${capteursPrix.map((x) => `<option value="${esc(x)}" ${x === e.entite_prix ? "selected" : ""}>${esc(nomEntite(x))} (${esc(x)})</option>`).join("")}</select></label>
          <div class="grille-tempo grille-prix"><span></span><span class="cap">${tr("Creuses")}</span><span class="cap">${tr("Pleines")}</span>${grille}</div>
          <label class="champ col"><span>${tr("Prix de base (couleur inconnue ou tarif non saisi)")}</span><span class="ligne gauche saisie-unite"><input type="number" step="0.0001" min="0" value="${e.prix_base || ""}" placeholder="0" data-champ="electricite" data-cle="prix_base"><span>€/kWh</span></span></label>
        </div>
        <div class="cond">
          <span class="titre-cond">${tr("Origine de l'électricité (batterie, solaire)")}</span>
          ${choixPuissance("entite_pv", tr("Production solaire réelle (W)"))}
          ${choixPuissance("entite_batterie", tr("Puissance de la batterie (W, charge > 0, décharge < 0)"))}
          ${choixPuissance("entite_reseau", tr("Puissance prise au réseau (W)"))}
          <label class="champ col"><span>${tr("Rendement aller-retour de la batterie")}</span><span class="ligne gauche saisie-unite"><input type="number" step="1" min="50" max="100" value="${Math.round((e.rendement_batterie ?? 0.85) * 100)}" data-champ="electricite" data-cle="rendement_batterie"><span>%</span></span></label>
          ${origine}
          <p class="aide">${tr("L'électricité consommée le jour vient surtout de la batterie et des panneaux : elle est comptée au prix réel. Solaire gratuit ; batterie au prix moyen de l'énergie qu'elle a stockée (heures creuses de la nuit, ou soleil), pertes comprises ; réseau au prix du moment. L'écart avec le prix du réseau est compté comme économie.")}</p>
        </div>
      </div>
    </section>`;
  }

  /** Chauffages électriques dont le coût est compté (puissance × temps de chauffe × prix du kWh). */
  _rendreChauffagesElectriques() {
    const c = this._config;
    const nomEntite = (x) => this._hass.states[x]?.attributes.friendly_name || x;
    const consommateursStock = new Set(c.stocks.flatMap((st) => st.consommateurs.flatMap((k) => [k.entity_id, ...(k.thermostats || [])])));
    const puissances = Object.keys(this._hass.states).filter((x) => x.startsWith("sensor.") && ["W", "kW"].includes(this._hass.states[x].attributes.unit_of_measurement))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const g = this._etat?.gains_solaires;
    const lignes = c.chauffages.filter((ch) => !consommateursStock.has(ch.entity_id)).map((ch) => {
      const a = c.electricite.appareils.find((x) => x.entity_id === ch.entity_id);
      const id = esc(ch.entity_id);
      const mois = g?.mois?.chauffage_equipements?.find((x) => x.entity_id === ch.entity_id);
      return `<tr><td><label class="champ"><input type="checkbox" ${a ? "checked" : ""} data-champ="elec-appareil" data-id="${id}" data-cle="compter"><span>${esc(this._nomChauffage(ch))}</span></label></td>
        <td>${a ? `<span class="ligne gauche saisie-unite"><input type="number" step="50" min="0" value="${a.puissance_w}" data-champ="elec-appareil" data-id="${id}" data-cle="puissance_w" aria-label="${esc(tr("Puissance de {nom}", { nom: this._nomChauffage(ch) }))}"><span>W</span></span>` : ""}</td>
        <td>${a ? `<select data-champ="elec-appareil" data-id="${id}" data-cle="entite_puissance" aria-label="${esc(tr("Capteur de puissance de {nom}", { nom: this._nomChauffage(ch) }))}">
          <option value="">${tr("— Puissance déclarée, quand il chauffe —")}</option>
          ${puissances.map((x) => `<option value="${esc(x)}" ${x === a.entite_puissance ? "selected" : ""}>${esc(nomEntite(x))} (${esc(x)})</option>`).join("")}</select>` : ""}</td>
        <td>${mois ? `${mois.kwh.toLocaleString(LOCALE(), { maximumFractionDigits: 1 })} kWh · ${mois.eur.toLocaleString(LOCALE(), { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €` : ""}</td></tr>`;
    }).join("");
    const total = g?.mois ? tr("{montant} € ce mois-ci ({energie} kWh)", { montant: (g.mois.chauffage_eur || 0).toLocaleString(LOCALE(), { minimumFractionDigits: 2, maximumFractionDigits: 2 }), energie: (g.mois.chauffage_kwh || 0).toLocaleString(LOCALE(), { maximumFractionDigits: 1 }) }) : "";
    return `<section class="carte">
      <h2>${tr("Chauffages électriques")}</h2>
      <p class="aide">${tr("Coût de l'électricité prise sur le réseau : puissance × temps où le chauffage chauffe vraiment (thermostat en chauffe ; fil pilote en marche) × prix du kWh du moment. Le temps chauffé par le surplus solaire n'est pas compté ici (il est dans les gains). Les appareils d'un stock (poêle) n'apparaissent pas.")}${total ? ` <strong>${total}</strong>.` : ""}</p>
      <table class="langages"><thead><tr><th>${tr("Chauffage")}</th><th>${tr("Puissance")}</th><th>${tr("Mesure")}</th><th>${tr("Ce mois-ci")}</th></tr></thead><tbody>${lignes}</tbody></table>
    </section>`;
  }

  /** Prévision solaire calibrée : report du rattrapage du chauffe-eau sur le solaire prévu. */
  _rendrePrevision() {
    const p = this._config.prevision;
    const info = this._etat?.prevision;
    const nomEntite = (x) => this._hass.states[x]?.attributes.friendly_name || x;
    const capteurs = (unites) => Object.keys(this._hass.states).filter((x) => x.startsWith("sensor.") && unites.includes(this._hass.states[x].attributes.unit_of_measurement))
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const choix = (cle, libelle, liste) => `<label class="champ col"><span>${libelle}</span><select data-champ="prevision" data-cle="${cle}">
      <option value="">${tr("— Aucun —")}</option>${liste.map((x) => `<option value="${esc(x)}" ${x === p[cle] ? "selected" : ""}>${esc(nomEntite(x))} (${esc(x)})</option>`).join("")}</select></label>`;
    const nombre = (cle, libelle, unite, pas = 0.1) => `<label class="champ col"><span>${libelle}</span><span class="ligne gauche saisie-unite"><input type="number" step="${pas}" min="0" value="${p[cle]}" data-champ="prevision" data-cle="${cle}"><span>${unite}</span></span></label>`;
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const etat = info?.actif ? `<div class="chiffres chiffres-stock">
        <div><strong>${fr(info.prevision_kwh)} kWh</strong><span>${tr("prévus {journee} (Forecast.Solar)", { journee: esc(info.journee) })}</span></div>
        <div><strong>× ${fr(info.coefficient, 2)}</strong><span>${tr("calibration sur {jours} jour(s)", { jours: info.jours_calibration })}${info.jours_calibration ? "" : ` (${tr("pas encore d'historique")})`}</span></div>
        <div><strong>${fr(info.surplus_kwh)} kWh</strong><span>${tr("surplus prévu pour la cascade")}</span></div>
      </div>` : "";
    return `<section class="carte">
      <h2>${tr("Prévision solaire")}</h2>
      <label class="champ"><input type="checkbox" ${p.actif ? "checked" : ""} data-champ="prevision" data-cle="actif"><span>${tr("Reporter le rattrapage du chauffe-eau sur le solaire prévu")}</span></label>
      <p class="aide">${tr("La veille, le surplus prévu (prévision × calibration − consommation de la maison (puissance de fond × durée de production) − batterie, moins une marge) couvre d'abord la durée du chauffe-eau du lendemain ; l'excédent réduit d'autant le rattrapage de la nuit en heures creuses, voire le supprime. La calibration compare chaque jour la production possible mesurée (capteur d'irradiance, insensible au bridage de la batterie pleine) à la prévision relevée le matin.")}</p>
      ${etat}
      ${p.actif ? `<div class="conditions">
        <div class="cond">
          <span class="titre-cond">${tr("Sources")}</span>
          ${choix("entite_prevision_jour", tr("Prévision aujourd'hui (kWh)"), capteurs(["kWh"]))}
          ${choix("entite_prevision_demain", tr("Prévision demain (kWh)"), capteurs(["kWh"]))}
          ${choix("entite_production_possible", tr("Production possible en direct (W)"), capteurs(["W", "kW"]))}
        </div>
        <div class="cond">
          <span class="titre-cond">${tr("Bilan de la journée solaire")}</span>
          <label class="champ col"><span>${tr("Consommation de la maison pendant la production")}</span><select data-champ="prevision" data-cle="mode_conso">
            <option value="puissance" ${p.mode_conso === "puissance" ? "selected" : ""}>${tr("Puissance de fond × durée de production (suit les saisons)")}</option>
            <option value="journee" ${p.mode_conso === "journee" ? "selected" : ""}>${tr("Quantité fixe par journée")}</option></select></label>
          ${p.mode_conso === "puissance" ? nombre("conso_maison_w", tr("Puissance de fond de la maison"), "W", 50) : nombre("conso_maison_kwh", tr("Consommation par journée solaire"), "kWh")}
          ${p.mode_conso === "puissance" && info?.actif ? `<small class="aide">${info.heures_production == null ? tr("Durée de production inconnue : la valeur en kWh est utilisée.")
            : tr("Durée de production {journee} : <strong>{heures} h</strong> ({origine}), soit <strong>{energie} kWh</strong> pour la maison.", { journee: esc(info.journee), heures: fr(info.heures_production), origine: info.source_heures === "mesure" ? tr("mesurée sur les derniers jours") : tr("lever → coucher du soleil, en attendant les mesures"), energie: fr(info.conso_maison_kwh) })}</small>` : ""}
          ${nombre("batterie_kwh", tr("Énergie prise par la batterie avant le surplus"), "kWh")}
          ${nombre("marge_pct", tr("Marge de sécurité"), "%", 5)}
        </div>
      </div>` : ""}
    </section>`;
  }

  /** Prévision courte (+1 à +4 h) : ciel clair × facteur appris × indice mesuré / courbe météo (0.14.0). */
  _rendrePrevisionCourte() {
    const p = this._config.prevision_courte;
    const info = this._etat?.prevision_courte || {};
    const nomEntite = (x) => this._hass.states[x]?.attributes.friendly_name || x;
    const courbes = Object.keys(this._hass.states).filter((x) => x.startsWith("sensor.") && this._hass.states[x].attributes.watts)
      .sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const choix = (cle, libelle) => `<label class="champ col"><span>${libelle}</span><select data-champ="prevision_courte" data-cle="${cle}">
      <option value="">${tr("— Aucune —")}</option>${courbes.map((x) => `<option value="${esc(x)}" ${x === p[cle] ? "selected" : ""}>${esc(nomEntite(x))} (${esc(x)})</option>`).join("")}</select></label>`;
    const nombre = (cle, libelle, unite, pas) => `<label class="champ col"><span>${libelle}</span><span class="ligne gauche saisie-unite"><input type="number" step="${pas}" min="0" value="${p[cle]}" data-champ="prevision_courte" data-cle="${cle}"><span>${unite}</span></span></label>`;
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const etat = p.actif && info.source ? `<div class="chiffres chiffres-stock">
        <div><strong>${fr(info.kwh_1h)} · ${fr(info.kwh_2h)} · ${fr(info.kwh_4h)} kWh</strong><span>${tr("prévus dans 1 h · 2 h · 4 h ({source})", { source: esc(tr(info.source)) })}</span></div>
        <div><strong>${info.indice == null ? "—" : fr(info.indice * 100, 0) + " %"}</strong><span>${tr("ciel clair mesuré (30 dernières min)")}</span></div>
        <div><strong>× ${fr(info.facteur, 2)}</strong><span>${tr("facteur de l'installation")}${info.jours_facteur ? ` (${tr("{jours} j", { jours: info.jours_facteur })})` : ` (${tr("par défaut")})`}</span></div>
        <div><strong>${info.ecart_1h_pct == null ? "—" : fr(info.ecart_1h_pct, 0) + " %"} · ${info.ecart_4h_pct == null ? "—" : fr(info.ecart_4h_pct, 0) + " %"}</strong><span>${tr("écart moyen à 1 h · 4 h")}${info.jours_precision ? ` ${tr("sur {jours} j", { jours: info.jours_precision })}` : ` (${tr("en observation")})`}</span></div>
      </div>` : "";
    return `<section class="carte">
      <h2>${tr("Prévision courte (prochaines heures)")}</h2>
      <label class="champ"><input type="checkbox" ${p.actif ? "checked" : ""} data-champ="prevision_courte" data-cle="actif"><span>${tr("Calculer la prévision des 4 prochaines heures")}</span></label>
      <p class="aide">${tr("Toutes les minutes : production de ciel clair de vos panneaux (position du soleil) × facteur de l'installation appris sur 14 jours × indice de ciel mesuré sur les 30 dernières minutes ; plus l'horizon est loin, plus la courbe météo (Open-Meteo Solar Forecast, attribut « watts ») prend le relais. Chaque prévision est comparée à la production réelle une et quatre heures plus tard : l'écart moyen sur 7 jours dira si l'on peut s'y fier (emprunt à la batterie, version suivante). Pour l'instant elle est seulement observée, elle ne pilote rien.")}</p>
      ${etat}
      ${p.actif ? `<div class="conditions">
        <div class="cond">
          <span class="titre-cond">${tr("Panneaux")}</span>
          ${nombre("inclinaison", tr("Inclinaison"), "°", 1)}
          ${nombre("orientation", tr("Orientation (180 = sud, 270 = ouest)"), "°", 1)}
          ${nombre("puissance_crete_w", tr("Puissance crête"), "W", 100)}
        </div>
        <div class="cond">
          <span class="titre-cond">${tr("Courbe météo")}</span>
          ${choix("entite_courbe", tr("Aujourd'hui (capteur avec attribut watts)"))}
          ${choix("entite_courbe_demain", tr("Demain (pour passer minuit)"))}
          <small class="aide">${tr("La production mesurée vient du capteur « Production possible en direct » de la prévision solaire, sinon de la production du surplus solaire.")}</small>
        </div>
      </div>` : ""}
    </section>`;
  }

  /**
   * Calcul à la demande (0.14.1) : le bouton est désactivé et animé jusqu'à la réponse,
   * un deuxième clic est ignoré ; le reste du panneau reste utilisable.
   */
  async _enAttente(cle, fonction) {
    if (this._occupe.has(cle)) return;
    this._occupe.add(cle);
    this._rendre();
    try {
      await fonction();
    } finally {
      this._occupe.delete(cle);
      this._rendre();
    }
  }

  /** Bouton d'une action longue : désactivé, avec une roue et un libellé d'attente pendant le calcul. */
  _boutonAttente(action, libelle, attente = tr("Calcul en cours…"), classe = "petit", actif = true) {
    const occupe = this._occupe.has(action);
    return `<button class="${classe} ${occupe ? "occupe" : ""}" data-action="${action}" ${occupe || !actif ? "disabled" : ""} aria-busy="${occupe}">${
      occupe ? `<span class="roue" aria-hidden="true"></span>${esc(attente)}` : esc(libelle)}</button>`;
  }

  /** Enregistreur d'analyse : télécharge le CSV des mesures minute par minute. */
  async _exporterEnregistreur() {
    try {
      const r = await this._hass.callWS({ type: "chauffage_sur_mesure/exporter", jours: Math.max(1, this._config.enregistreur_jours || 14) });
      const lien = document.createElement("a");
      lien.href = URL.createObjectURL(new Blob([r.csv], { type: "text/csv;charset=utf-8" }));
      lien.download = `chauffage_sur_mesure_mesures_${new Date().toISOString().slice(0, 10)}.csv`;
      lien.click();
      setTimeout(() => URL.revokeObjectURL(lien.href), 5000);
      this._message = { type: "info", texte: tr("Export : {n} ligne(s).", { n: r.lignes }) };
    } catch (e) {
      this._message = { type: "erreur", texte: tr("Export impossible : {erreur}", { erreur: e?.message || e }) };
    }
  }

  /** Mode vacances : périodes d'un calendrier Home Assistant (local, Google…) ou saisies ici. */
  _rendreVacances() {
    const v = this._config.vacances;
    const en = this._etat?.vacances;
    const nomEntite = (x) => this._hass.states[x]?.attributes.friendly_name || x;
    const calendriers = Object.keys(this._hass.states).filter((x) => x.startsWith("calendar.")).sort((a, b) => nomEntite(a).localeCompare(nomEntite(b), "fr"));
    const champ = (cle) => `data-champ="vacances" data-cle="${cle}"`;
    const periodes = v.periodes.map((p, i) => `<tr>
        <td><input value="${esc(p.nom)}" data-champ="vacances-periode" data-index="${i}" data-cle="nom" aria-label="${tr("Nom de la période")}"></td>
        <td><input type="datetime-local" value="${esc(p.debut)}" data-champ="vacances-periode" data-index="${i}" data-cle="debut" aria-label="${tr("Début")}"></td>
        <td><input type="datetime-local" value="${esc(p.fin)}" data-champ="vacances-periode" data-index="${i}" data-cle="fin" aria-label="${tr("Fin")}"></td>
        <td><button class="icone" data-action="retirer-periode-vacances" data-valeur="${i}" aria-label="${tr("Retirer la période")}">✕</button></td></tr>`).join("");
    const fin = (t) => new Date(t).toLocaleString(LOCALE(), { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    return `<section class="carte">
      <h2>${tr("Vacances")}</h2>
      <label class="champ"><input type="checkbox" ${v.actif ? "checked" : ""} ${champ("actif")}><span>${tr("Mode vacances automatique")}</span></label>
      <p class="aide">${tr("Pendant une période de vacances (en mode Automatique) : chaque chauffage reçoit son action d'arrêt (hors-gel), la maison est considérée absente et le rattrapage du chauffe-eau en heures creuses peut être suspendu. Le mode se termine quelques heures avant la fin de la période pour retrouver une maison chaude. Présent forcé, Invité et Arrêt restent prioritaires.")}</p>
      ${en ? `<p class="decision">${tr("En cours :")} <strong>${esc(en.nom)}</strong> — ${tr("chauffage relancé le {relance}, retour le {retour}.", { relance: fin(en.fin_mode), retour: fin(en.fin) })}</p>` : ""}
      ${v.actif ? `<div class="conditions">
        <div class="cond">
          <span class="titre-cond">${tr("Périodes")}</span>
          <label class="champ col"><span>${tr("Source")}</span><select ${champ("source")}>
            <option value="calendrier" ${v.source === "calendrier" ? "selected" : ""}>${tr("Calendrier Home Assistant (local, Google Agenda…)")}</option>
            <option value="interne" ${v.source === "interne" ? "selected" : ""}>${tr("Périodes saisies ici")}</option></select></label>
          ${v.source === "calendrier" ? `<label class="champ col"><span>${tr("Calendrier")}</span><select ${champ("entite_calendrier")}><option value="">${tr("— Choisir —")}</option>
              ${calendriers.map((x) => `<option value="${esc(x)}" ${x === v.entite_calendrier ? "selected" : ""}>${esc(nomEntite(x))} (${esc(x)})</option>`).join("")}</select></label>
            <label class="champ col"><span>${tr("Seulement les événements contenant (vide = tous)")}</span><input value="${esc(v.mot_cle)}" ${champ("mot_cle")} placeholder="${tr("ex. vacances")}"></label>`
          : `${periodes ? `<table class="langages"><thead><tr><th>${tr("Nom")}</th><th>${tr("Début")}</th><th>${tr("Fin")}</th><th></th></tr></thead><tbody>${periodes}</tbody></table>` : `<p class="aide">${tr("Aucune période.")}</p>`}
            <button class="petit" data-action="ajouter-periode-vacances">${tr("+ Période")}</button>`}
        </div>
        <div class="cond">
          <span class="titre-cond">${tr("Retour et chauffe-eau")}</span>
          <label class="champ col"><span>${tr("Relancer le chauffage avant la fin de la période")}</span><span class="ligne gauche saisie-unite"><input type="number" step="1" min="0" value="${v.anticipation_h}" ${champ("anticipation_h")}><span>${tr("heures avant")}</span></span></label>
          <label class="champ"><input type="checkbox" ${v.suspendre_chauffe_eau ? "checked" : ""} ${champ("suspendre_chauffe_eau")}><span>${tr("Suspendre le rattrapage du chauffe-eau en heures creuses (le solaire continue)")}</span></label>
        </div>
      </div>` : ""}
    </section>`;
  }

  // Onglet À propos -------------------------------------------------------------------

  /** Synthèse des fonctionnalités, auteur, version, lignes de code et taille de l'installation. */
  /** Maison et bilan (0.14.1) : surfaces, rendements, et ce que le bilan a déjà enregistré. */
  _rendreBilanMaison() {
    const b = this._config.bilan;
    const etat = this._etat?.bilan || {};
    const fr = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString(LOCALE(), { maximumFractionDigits: d }));
    const champ = (cle, valeur, unite, pas = 1, extra = "") => `<span class="ligne gauche saisie-unite"><input type="number" step="${pas}" min="0" value="${valeur ?? ""}" data-champ="bilan" data-cle="${cle}" ${extra}><span>${unite}</span></span>`;
    const gerees = this._config.chauffages.filter((x) => !x.exclu);
    const nomCh = (e) => { const x = this._config.chauffages.find((y) => y.entity_id === e); return x?.nom || this._hass.states[e]?.attributes.friendly_name || e; };
    const somme = b.pieces.reduce((t, p) => t + (p.surface_m2 || 0), 0);
    const tempsPieces = this._etat?.temperatures_pieces || {};
    // Températures de référence possibles : ses chauffages, puis les capteurs de température
    const capteursT = Object.keys(this._hass.states).filter((e) => e.startsWith("sensor.") && this._hass.states[e].attributes.device_class === "temperature")
      .sort((a, x) => nomCh(a).localeCompare(nomCh(x), "fr"));
    const lignesPieces = b.pieces.map((p, i) => {
      const options = [["", tr("Moyenne de ses chauffages")], ...p.chauffages.map((e) => [e, tr("Thermostat : {nom}", { nom: nomCh(e) })]), ...capteursT.map((e) => [e, tr("Capteur : {nom}", { nom: nomCh(e) })])];
      if (p.temperature && !options.some(([v]) => v === p.temperature)) options.push([p.temperature, p.temperature]);
      return `<tr>
        <td><input value="${esc(p.nom)}" data-champ="bilan-piece" data-index="${i}" data-cle="nom" aria-label="${tr("Nom de la pièce")}"></td>
        <td><span class="ligne gauche saisie-unite"><input type="number" step="0.5" min="0" class="court" value="${p.surface_m2 || ""}" data-champ="bilan-piece" data-index="${i}" data-cle="surface_m2" aria-label="${tr("Surface")}"><span>m²</span></span></td>
        <td><select data-champ="bilan-piece" data-index="${i}" data-cle="temperature" aria-label="${tr("Température de référence")}">${options.map(([v, l]) => `<option value="${esc(v)}" ${v === p.temperature ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
          ${tempsPieces[p.id] != null ? `<small class="aide">${fr(tempsPieces[p.id])} °C</small>` : ""}</td>
        <td>${p.chauffages.length ? p.chauffages.map((e) => esc(nomCh(e))).join("<br>") : `<span class="aide">${tr("aucun")}</span>`}</td>
        <td><button class="icone" data-action="retirer-piece" data-index="${i}" aria-label="${tr("Retirer la pièce")}">✕</button></td></tr>`;
    }).join("");
    const lignes = gerees.map((x) => `<tr><td>${esc(nomCh(x.entity_id))}</td>
      <td><select data-champ="bilan-chauffage-piece" data-id="${esc(x.entity_id)}" aria-label="${tr("Pièce du chauffage")}">
        <option value="">${tr("— Aucune —")}</option>${b.pieces.map((p) => `<option value="${esc(p.id)}" ${p.chauffages.includes(x.entity_id) ? "selected" : ""}>${esc(p.nom)}</option>`).join("")}</select></td>
      <td>${champ(`rendement|${x.entity_id}`, b.rendements_chauffages[x.entity_id] || 1, "", 0.1, `aria-label="${tr("Chaleur par kWh électrique")}" class="court"`)}</td></tr>`).join("");
    const sansPiece = gerees.filter((x) => !b.pieces.some((p) => p.chauffages.includes(x.entity_id))).length;
    const j = etat.dernier_jour;
    const dernier = j ? `<div class="chiffres chiffres-stock">
        <div><strong>${fr(j.chaleur_total_kwh)} kWh</strong><span>${tr("chaleur fournie le {date}", { date: new Date(`${j.j}T12:00:00`).toLocaleDateString(LOCALE()) })}</span></div>
        <div><strong>${fr(j.achat_total_kwh)} kWh</strong><span>${tr("énergie achetée (électricité et combustibles)")}</span></div>
        <div><strong>${fr(j.dju)}</strong><span>${tr("degrés-jours (extérieur {exterieur} °C, intérieur {interieur} °C)", { exterieur: fr(j.t_ext), interieur: fr(j.t_int) })}</span></div>
      </div>` : `<p class="aide">${tr("Premier bilan journalier à minuit.")}</p>`;
    return `<section class="carte">
      <h2>${tr("La maison")}</h2>
      <p class="aide">${tr("Sert au bilan énergétique et, plus tard, à l'onglet Analyse : la surface ramène les déperditions au m² (qualité de l'isolation) ; la surface d'une pièce pondère sa température dans la moyenne de la maison et révèle une pièce qui perd plus que les autres.")}</p>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Surface habitable chauffée")}</span>${champ("surface_m2", b.surface_m2 || "", "m²", 1)}</label>
      </div>
      <h3>${tr("Pièces")}</h3>
      <p class="aide">${tr("Une pièce regroupe un ou plusieurs chauffages (salon : poêle et radiateurs). Sa température de référence : un capteur de la pièce, le thermostat d'un de ses chauffages, ou la moyenne de ses chauffages. Le bilan garde chaque chauffage à part : changer un regroupement plus tard ne fait rien perdre.")}</p>
      ${b.pieces.length ? `<div class="defilement"><table><thead><tr><th>${tr("Pièce")}</th><th>${tr("Surface")}</th><th>${tr("Température de référence")}</th><th>${tr("Chauffages")}</th><th></th></tr></thead><tbody>${lignesPieces}</tbody></table></div>` : ""}
      <div class="ligne gauche">
        <button class="petit" data-action="ajouter-piece">${tr("+ Pièce")}</button>
        ${this._etat?.zones ? `<button class="petit" data-action="proposer-pieces">${b.pieces.length ? tr("Refaire d'après les zones de Home Assistant") : tr("Proposer d'après les zones de Home Assistant")}</button>` : ""}
      </div>
      ${somme ? `<p class="aide">${tr("Total des pièces : {surface} m²", { surface: fr(somme) })}${b.surface_m2 ? ` ${tr("sur {surface} m² habitables", { surface: fr(b.surface_m2) })}` : ""}.</p>` : ""}
      <h3>${tr("Chauffages")}</h3>
      <p class="aide">${tr("Pour regrouper deux pièces, rangez les chauffages de l'une dans l'autre, puis retirez la pièce vide. Rendement : chaleur fournie par kWh électrique — 1 pour un radiateur, 3 à 4 pour une clim réversible ; le poêle est compté par son stock de combustible.")}</p>
      ${sansPiece && b.pieces.length ? `<p class="message">${tr("{n} chauffage(s) sans pièce.", { n: sansPiece })}</p>` : ""}
      <div class="defilement"><table><thead><tr><th>${tr("Chauffage")}</th><th>${tr("Pièce")}</th><th>${tr("Rendement")}</th></tr></thead><tbody>${lignes}</tbody></table></div>
      <h3>${tr("Combustibles")}</h3>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Pellets : énergie")}</span>${champ("pci|pellets", b.pci.pellets, tr("kWh/kg"), 0.1)}</label>
        <label class="champ col"><span>${tr("Rendement du poêle")}</span>${champ("rendement_stock|pellets", Math.round(b.rendements.pellets * 100), "%", 1)}</label>
        <label class="champ col"><span>${tr("Fuel : énergie")}</span>${champ("pci|fuel", b.pci.fuel, tr("kWh/L"), 0.1)}</label>
        <label class="champ col"><span>${tr("Rendement de la chaudière")}</span>${champ("rendement_stock|fuel", Math.round(b.rendements.fuel * 100), "%", 1)}</label>
      </div>
    </section>
    <section class="carte">
      <h2>${tr("Bilan énergétique")}</h2>
      <label class="champ"><input type="checkbox" ${b.actif ? "checked" : ""} data-champ="bilan" data-cle="actif"><span>${tr("Enregistrer le bilan énergétique")}</span></label>
      <p class="aide">${tr("Chaque minute, sans calcul lourd : par pièce, températures, consignes (prévue et appliquée), énergie électrique, part solaire, énergie achetée, chaleur fournie, fenêtres et réglages manuels ; pour la maison, température extérieure, mode, Tempo et combustibles. Gardé en kWh (stable), les euros n'en sont que la traduction. Détail toutes les 5 min pour tracer les événements, bilan horaire et journalier sur plusieurs années, journal des fenêtres ouvertes, réglages manuels et changements de mode.")}</p>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Détail 5 min gardé")}</span>${champ("detail_jours", b.detail_jours, "jours", 1)}</label>
        <label class="champ col"><span>${tr("Bilan gardé")}</span>${champ("annees", b.annees, "ans", 1)}</label>
      </div>
      ${dernier}
      ${this._rendreApportsEtPoele()}
      <p class="decision">${etat.heures ? tr("{heures} heures et {jours} jour(s) enregistrés, {evenements} événement(s), détail de {pieces} pièce(s).", { heures: Number(etat.heures).toLocaleString(LOCALE()), jours: etat.jours, evenements: etat.evenements, pieces: etat.pieces_detail }) : tr("Rien d'enregistré pour l'instant : premières heures après la mise à jour.")}</p>
    </section>`;
  }

  /** 0.16.1 : chaleur du poêle par zone, électricité auxiliaire, apports gratuits. */
  _rendreApportsEtPoele() {
    const b = this._config.bilan;
    const nom = (e) => this._config.chauffages.find((x) => x.entity_id === e)?.nom || this._hass.states[e]?.attributes.friendly_name || e;
    const gerees = this._config.chauffages.filter((x) => !x.exclu);
    const etats = this._hass.states;
    const par = (filtre) => Object.keys(etats).filter(filtre).sort((x, y) => nom(x).localeCompare(nom(y), "fr"));
    const binaires = par((e) => e.startsWith("binary_sensor."));
    const compteurs = par((e) => e.startsWith("sensor.") && ["kWh", "Wh", "W", "kW"].includes(etats[e].attributes.unit_of_measurement));
    const puissances = par((e) => e.startsWith("sensor.") && ["W", "kW"].includes(etats[e].attributes.unit_of_measurement));
    const options = (liste, choisi, vide) => `<option value="">${vide}</option>${liste.map((e) => `<option value="${esc(e)}" ${e === choisi ? "selected" : ""}>${esc(nom(e))} (${esc(e)})</option>`).join("")}`;
    const stocks = this._config.stocks || [];
    const zones = stocks.map((st) => {
      const choisis = b.zones_combustible[st.id] || [];
      return `<h3>${tr("Chaleur {nom} : zones alimentées", { nom: esc(st.nom || st.id) })}</h3>
        <p class="aide">${tr("Cochez les chauffages (zones) que ce combustible chauffe. Sa chaleur est partagée entre eux selon les minutes où chaque zone demande de la chaleur (capteur facultatif), sinon selon leur temps de chauffe. Indicatif : des pièces ouvertes se partagent la chaleur.")}</p>
        <div class="defilement"><table><thead><tr><th>${tr("Alimenté")}</th><th>${tr("Chauffage")}</th><th>${tr("Capteur « demande de chaleur »")}</th></tr></thead><tbody>
        ${gerees.map((x) => `<tr><td><input type="checkbox" ${choisis.includes(x.entity_id) ? "checked" : ""} data-champ="bilan" data-cle="zone|${esc(st.id)}|${esc(x.entity_id)}" aria-label="${esc(tr("{nom} alimenté", { nom: nom(x.entity_id) }))}"></td>
          <td>${esc(nom(x.entity_id))}</td>
          <td>${choisis.includes(x.entity_id) ? `<select data-champ="bilan" data-cle="demande|${esc(x.entity_id)}" aria-label="${tr("Demande de chaleur")}">${options(binaires, b.demandes[x.entity_id], "— Aucun —")}</select>` : ""}</td></tr>`).join("")}
        </tbody></table></div>`;
    }).join("");
    const aux = b.auxiliaires.map((a, i) => `<tr>
        <td><select data-champ="bilan" data-cle="aux|${i}|entite" aria-label="${tr("Compteur")}">${options(compteurs, a.entite, tr("— Choisir —"))}</select></td>
        <td><select data-champ="bilan" data-cle="aux|${i}|chauffage" aria-label="${tr("Chauffage concerné")}">${options(gerees.map((x) => x.entity_id), a.chauffage, tr("— Maison —"))}</select></td>
        <td><button class="icone" data-action="retirer-aux" data-index="${i}" aria-label="${tr("Retirer")}">✕</button></td></tr>`).join("");
    const r = this._config.reglages?.solaire || {};
    return `<h3>${tr("Électricité auxiliaire")}</h3>
      <p class="aide">${tr("Électricité consommée par un chauffage en plus de son énergie principale : prise du poêle (allumage, ventilateurs, vis), circulateur… Un compteur en kWh est préférable (écart entre deux lectures) ; une puissance en W est intégrée minute par minute. Comptée en électricité achetée (coût compris) et en chaleur fournie.")}</p>
      ${aux ? `<div class="defilement"><table><thead><tr><th>${tr("Compteur ou puissance")}</th><th>${tr("Chauffage concerné")}</th><th></th></tr></thead><tbody>${aux}</tbody></table></div>` : ""}
      <button class="petit" data-action="ajouter-aux">${tr("+ Compteur auxiliaire")}</button>
      ${zones}
      <h3>${tr("Apports gratuits")}</h3>
      <p class="aide">${tr("Chaleur que la maison reçoit sans la payer en chauffage : électroménager, éclairage et informatique (mesurés : consommation de la maison moins chauffage, chauffe-eau et auxiliaires), occupants (estimés) et soleil par les vitres (appris en comparant les journées ensoleillées, avec la production solaire comme indicateur). Ils rendent les déperditions plus justes et ont leur ligne dans l'analyse.")}</p>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Consommation de la maison")}</span><select data-champ="bilan" data-cle="entite_conso_maison">${options(puissances, b.entite_conso_maison, r.entite_consommation ? tr("— Celle du surplus solaire ({entite}) —", { entite: esc(nom(r.entite_consommation)) }) : tr("— Aucune —"))}</select></label>
        <label class="champ col"><span>${tr("Production solaire (ensoleillement)")}</span><select data-champ="bilan" data-cle="entite_production">${options(puissances, b.entite_production, tr("— Celle de la prévision / du surplus —"))}</select></label>
      </div>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Électricité restituée en chaleur")}</span><span class="ligne gauche saisie-unite"><input type="number" min="0" max="100" step="5" class="court" value="${Math.round(b.part_electromenager * 100)}" data-champ="bilan" data-cle="part_electromenager"><span>%</span></span></label>
        <label class="champ col"><span>${tr("Chaleur d'une personne présente")}</span><span class="ligne gauche saisie-unite"><input type="number" min="0" max="300" step="10" class="court" value="${b.occupant_w}" data-champ="bilan" data-cle="occupant_w"><span>W</span></span></label>
        <label class="champ col"><span>${tr("Déperdition : jour écarté si l'intérieur varie de plus de")}</span><span class="ligne gauche saisie-unite"><input type="number" min="0.1" max="5" step="0.1" class="court" value="${b.variation_int_max}" data-champ="bilan" data-cle="variation_int_max"><span>°C</span></span></label>
      </div>
      <p class="aide">${tr("Un jour où la maison se réchauffe (ou se refroidit) stocke (ou rend) de la chaleur dans les murs : compté, il fausserait la déperdition.")}</p>
      <h3>${tr("Repère de performance")}</h3>
      <p class="aide">${tr("L'onglet Analyse projette la période choisie sur une saison de chauffe normale (par les degrés-jours) et la place sur une échelle de A à G, comme l'étiquette énergie du DPE. Chauffage seul, usage réel : c'est un repère, pas un DPE.")}</p>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Degrés-jours d'une saison normale chez vous (base 18)")}</span><span class="ligne gauche saisie-unite"><input type="number" min="100" max="6000" step="50" class="court" value="${b.dju_saison}" data-champ="bilan" data-cle="dju_saison"><span>DJU</span></span></label>
        <label class="champ col"><span>${tr("Énergie primaire par kWh électrique (0 = valeur réglementaire du jour)")}</span><input type="number" min="0" max="5" step="0.1" class="court" value="${b.coef_ep_elec}" data-champ="bilan" data-cle="coef_ep_elec"></label>
        <label class="champ col"><span>${tr("Énergie primaire par kWh de combustible")}</span><input type="number" min="0.1" max="5" step="0.1" class="court" value="${b.coef_ep_combustible}" data-champ="bilan" data-cle="coef_ep_combustible"></label>
      </div>
      <div class="ligne gauche">
        ${"ABCDEF".split("").map((c, i) => `<label class="champ col"><span>${tr("Classe {classe} : moins de", { classe: c })}</span><span class="ligne gauche saisie-unite"><input type="number" min="1" max="2000" step="1" class="court" value="${b.seuils_classes[i]}" data-champ="bilan" data-cle="seuil|${i}"><span>kWh/m²/an</span></span></label>`).join("")}
      </div>
      <p class="aide">${tr("Degrés-jours : environ 2 300 dans le nord de la France d'octobre à mi-mai, moins dans l'ouest et le sud, plus dans l'est et en montagne (Météo-France publie les normales de chaque station). Électricité : 1,9 en 2026, 1,7 à partir de 2027 pour le DPE. Les seuils par défaut sont ceux du DPE (A < 70, B < 110, C < 180, D < 250, E < 330, F < 420 kWh/m²/an).")}</p>`;
  }

  /** Enregistreur d'analyse (0.14.0) : durée gardée et export CSV. */
  _rendreEnregistreur() {
    const e = this._etat?.enregistreur || {};
    const date = (t) => (t ? new Date(t).toLocaleString(LOCALE(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
    return `<section class="carte">
      <h2>${tr("Enregistreur d'analyse")}</h2>
      <p class="aide">${tr("L'intégration garde elle-même, minute par minute, ce qui sert à ses décisions : production possible, consommation, batterie (W et %), surplus instantané et lissé, équipements actifs, prix du kWh, mode, prévision courte. Les analyses et réglages de la cascade ne dépendent ainsi plus de l'historique de Home Assistant. Fichier séparé, écrit au plus tous les quarts d'heure (≈ 1 Mo pour 14 jours). 0 jour = arrêté.")}</p>
      <div class="ligne gauche">
        <label class="champ col"><span>${tr("Durée gardée")}</span><span class="ligne gauche saisie-unite"><input type="number" min="0" max="60" step="1" value="${this._config.enregistreur_jours}" data-champ="enregistreur"><span>${tr("jours")}</span></span></label>
        ${this._boutonAttente("exporter-enregistreur", tr("Télécharger (CSV)"), tr("Préparation…"), "petit", !!e.lignes)}
      </div>
      <p class="decision">${e.lignes ? tr("{n} minutes enregistrées, du {debut} au {fin}.", { n: Number(e.lignes).toLocaleString(LOCALE()), debut: date(e.debut), fin: date(e.fin) }) : tr("Aucune mesure enregistrée pour l'instant.")}</p>
    </section>`;
  }

  _rendreAPropos() {
    if (!this._aPropos && !this._lectureAPropos) {
      this._lectureAPropos = true;
      this._hass.callWS({ type: "chauffage_sur_mesure/a_propos" })
        .then((r) => { this._aPropos = r; })
        .catch((e) => { this._aPropos = { erreur: e?.message || String(e) }; })
        .finally(() => { this._lectureAPropos = false; this._rendre(); });
    }
    const a = this._aPropos;
    const n = (v) => Number(v).toLocaleString(LOCALE());
    const version = a?.version || VERSION_PANNEAU;
    const langages = a?.langages ? Object.entries(a.langages).sort((x, y) => y[1].code - x[1].code) : [];
    const max = Math.max(1, ...langages.map(([, v]) => v.code));
    const code = !a ? `<p class="aide">${tr("Comptage en cours…")}</p>` : a.erreur ? `<p class="message erreur">${esc(a.erreur)}</p>` : `
      <div class="chiffres">
        <div><strong>${n(a.total.code)}</strong><span>${tr("lignes de code")}</span></div>
        <div><strong>${n(a.total.lignes)}</strong><span>${tr("lignes au total")}</span></div>
        <div><strong>${n(a.total.fichiers)}</strong><span>${tr("fichiers")}</span></div>
      </div>
      <table class="langages"><thead><tr><th>${tr("Langage")}</th><th>${tr("Fichiers")}</th><th>${tr("Lignes de code")}</th><th></th></tr></thead><tbody>
        ${langages.map(([nom, v]) => `<tr><td>${esc(nom)}</td><td>${n(v.fichiers)}</td><td>${n(v.code)}</td>
          <td class="barre-cellule"><span class="barre" style="width:${Math.round((v.code / max) * 100)}%"></span></td></tr>`).join("")}
      </tbody></table>
      <p class="aide">${tr("Comptées sur les fichiers installés dans Home Assistant (lignes non vides), hors tests.")}</p>`;
    const i = a?.installation || {};
    const installation = a?.installation ? `<dl class="installation">
        <dt>${tr("Chauffages")}</dt><dd>${tr("{geres} gérés sur {total}", { geres: n(i.chauffages_geres), total: n(i.chauffages) })}</dd>
        <dt>${tr("Relais (cascade, chauffe-eau)")}</dt><dd>${n(i.relais)}</dd>
        <dt>${tr("Plannings · programmes · modèles")}</dt><dd>${n(i.plannings)} · ${n(i.programmes)} · ${n(i.modeles)}</dd>
        <dt>${tr("Personnes suivies")}</dt><dd>${n(i.personnes)}</dd>
        <dt>${tr("Lignes du journal")}</dt><dd>${n(i.entrees_journal)}</dd>
        <dt>${tr("Home Assistant")}</dt><dd>${esc(a.version_home_assistant || "")}</dd>
      </dl>` : "";
    return `<div class="a-propos">
      <section class="carte identite">
        <div class="logo grand" aria-hidden="true"><svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 3c2 3 5 5 5 9a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-8z"/></svg></div>
        <div>
          <h2>${tr("Chauffage intelligent sur mesure")}</h2>
          <p class="sous-titre">${tr("Gestion du chauffage, du surplus solaire et du chauffe-eau pour Home Assistant")}</p>
          <p class="pastilles-a-propos"><span class="pastille-version">${tr("Version {version}", { version: esc(version) })}</span>
            <span>${tr("Intégration")} <code>chauffage_sur_mesure</code></span><span>${tr("En production depuis le 19/12/2026")}</span></p>
          <p>${tr("Conçue par")} <strong>${esc(AUTEUR)}</strong>${tr(", développée avec son assistant")} <strong>Claude</strong> ${tr("(Anthropic).")}</p>
        </div>
      </section>
      <div class="grille2">
        <section class="carte"><h2>${tr("Code")}</h2>${code}</section>
        <section class="carte"><h2>${tr("Votre installation")}</h2>${installation || `<p class="aide">${tr("Lecture en cours…")}</p>`}</section>
      </div>
      ${this._rendreEnregistreur()}
      ${this._rendreEntites(a)}
      <section class="carte">
        <h2>${tr("Fonctionnalités")}</h2>
        <div class="fonctionnalites">${FONCTIONNALITES.map(([titre, liste]) => `<div class="cond"><span class="titre-cond">${esc(tr(titre))}</span>
          <ul>${liste.map((f) => `<li>${esc(tr(f))}</li>`).join("")}</ul></div>`).join("")}</div>
      </section>
    </div>`;
  }

  /**
   * Entités créées par l'intégration (0.19.1), groupées, avec leur état et un commentaire.
   * La liste vient du registre des entités : elle suit l'installation (chauffages, stocks…).
   */
  _rendreEntites(a) {
    if (!a || a.erreur || !Array.isArray(a.entites)) return "";
    const domaines = traduit({ sensor: n_("Capteur"), binary_sensor: n_("Capteur binaire"), select: n_("Sélecteur"), switch: n_("Interrupteur") });
    const etat = (e) => {
      if (e.desactivee) return `<span class="aide">${tr("désactivée")}</span>`;
      if (e.etat == null) return `<span class="aide">—</span>`;
      if (e.etat === "unavailable" || e.etat === "unknown") return `<span class="aide">${e.etat === "unknown" ? "inconnu" : "indisponible"}</span>`;
      if (e.etat === "on" || e.etat === "off") return e.etat === "on" ? tr("allumé") : tr("éteint");
      const nombre = Number(e.etat);
      const texte = e.etat !== "" && Number.isFinite(nombre) ? nombre.toLocaleString(LOCALE(), { maximumFractionDigits: 2 }) : e.etat;
      return `${esc(texte)}${e.unite ? ` ${esc(e.unite)}` : ""}`;
    };
    const groupes = [...new Set(a.entites.map((e) => e.groupe))];
    const blocs = groupes.map((g) => {
      const liste = a.entites.filter((e) => e.groupe === g);
      return `<tr class="groupe-entites"><th colspan="3">${esc(tr(g))} <span class="aide">(${liste.length})</span></th></tr>` +
        liste.map((e) => `<tr>
          <td><button type="button" class="lien-entite" data-action="ouvrir-entite" data-entite="${esc(e.entity_id)}" title="${tr("Ouvrir la fiche de l'entité")}">${esc(e.nom)}</button>
            <div class="aide"><code>${esc(e.entity_id)}</code> · ${esc(domaines[e.domaine] || e.domaine)}</div></td>
          <td class="etat-entite">${etat(e)}</td>
          <td>${esc(tr(e.commentaire))}</td></tr>`).join("");
    }).join("");
    return `<section class="carte" data-rubrique="entites">
      <h2>${tr("Entités créées par l'intégration")} <span class="aide">(${a.entites.length})</span></h2>
      <p class="aide">${tr("Capteurs, sélecteurs et interrupteurs utilisables dans vos tableaux de bord et vos automatisations. Les entités d'un chauffage ou d'un stock apparaissent et disparaissent avec lui. Cliquez sur un nom pour ouvrir sa fiche.")}</p>
      <table class="entites"><thead><tr><th>${tr("Entité")}</th><th>${tr("État")}</th><th>${tr("Rôle")}</th></tr></thead><tbody>${blocs}</tbody></table>
    </section>`;
  }

  // Onglet Journal ----------------------------------------------------------------------

  /** Dernières actions de l'intégration, avec leur raison. */
  _rendreJournal() {
    // Le journal est conservé au redémarrage (200 dernières lignes) ; filtre par chauffage.
    const filtre = this._filtreJournal || "";
    const toutes = this._etat?.journal || [];
    const entites = [...new Set(toutes.map((l) => l.entite))];
    const choix = [`<option value="">${tr("Tout")}</option>`, ...entites.map((e) => {
      const ch = this._config.chauffages.find((c) => c.entity_id === e);
      const nom = e ? (ch ? this._nomChauffage(ch) : e) : tr("Général");
      return `<option value="${esc(e || "__general")}" ${filtre === (e || "__general") ? "selected" : ""}>${esc(nom)}</option>`;
    })].join("");
    const lignes = toutes.filter((l) => !filtre || (l.entite || "__general") === filtre).map((l) => {
      const ch = this._config.chauffages.find((c) => c.entity_id === l.entite);
      const qui = l.entite ? (ch ? this._nomChauffage(ch) : l.entite) : tr("Général");
      const date = new Date(l.date).toLocaleString(LOCALE(), { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
      return `<tr><td>${esc(date)}</td><td>${esc(qui)}</td><td>${esc(l.texte)}</td></tr>`;
    }).join("");
    return `<section class="carte"><div class="ligne"><h2>${tr("Journal")}</h2><span class="ligne"><select id="filtre-journal" aria-label="${tr("Filtrer le journal")}">${choix}</select><button data-action="recharger">${tr("Actualiser")}</button></span></div>
      <table><thead><tr><th>${tr("Date")}</th><th>${tr("Chauffage")}</th><th>${tr("Action")}</th></tr></thead><tbody>${lignes || `<tr><td colspan="3" class="aide">${tr("Rien pour l'instant.")}</td></tr>`}</tbody></table></section>`;
  }
}

/* Styles : suivent le thème de Home Assistant (clair ou sombre), avec l'orange comme accent. */
const STYLE = `
:host { display:block; --accent:#FF8A3D; --accent-texte:#FFB07A; --accent-doux:#2A2117; --accent-fond:#1F1913; --fond:#0F1115;
  --carte:#171A21; --texte:#E8EAED; --doux:#A3ACB9; --tres-doux:#7D8695; --bord:#262B35; --bord-champ:#303643; --rouge:#FF8F8F;
  font-family:Inter, system-ui, -apple-system, "Segoe UI", sans-serif; color:var(--texte); background:var(--fond); min-height:100vh; color-scheme:dark; }
* { box-sizing:border-box; }
.page { max-width:1400px; margin:0 auto; padding:24px; display:flex; flex-direction:column; gap:18px; }
header { display:flex; align-items:center; gap:16px; flex-wrap:wrap; }
.logo { width:44px; height:44px; border-radius:14px; background:var(--accent-doux); color:var(--accent); flex:none; display:flex; align-items:center; justify-content:center; }
.titre { flex:1 1 auto; } h1 { margin:0; font-size:22px; font-weight:700; letter-spacing:-.01em; } h2 { margin:0 0 10px; font-size:17px; } h3 { margin:18px 0 8px; font-size:13px; text-transform:uppercase; letter-spacing:.06em; color:var(--doux); }
.actions { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
nav { display:flex; gap:4px; flex-wrap:wrap; background:var(--carte); border:1px solid var(--bord); border-radius:999px; padding:5px; }
.onglet { border:0; background:transparent; color:var(--doux); padding:9px 14px; border-radius:999px; font:inherit; font-size:14px; cursor:pointer; }
.onglet.actif { background:var(--accent-doux); color:var(--accent-texte); font-weight:600; } .onglet small { font-size:10px; opacity:.7; }
button { font:inherit; font-size:14px; min-height:40px; padding:0 14px; border-radius:12px; border:1px solid var(--bord-champ); background:#1F232C; color:var(--texte); cursor:pointer; }
a, button.lien { color:var(--accent-texte); }
button:disabled { opacity:.45; cursor:default; } button.principal { background:var(--accent); border-color:var(--accent); color:#1A0F06; font-weight:600; }
button.occupe { cursor:progress; opacity:.85; display:inline-flex; align-items:center; gap:8px; }
.roue { width:14px; height:14px; border:2px solid currentColor; border-right-color:transparent; border-radius:50%; display:inline-block; animation:tourner .8s linear infinite; }
@keyframes tourner { to { transform:rotate(360deg); } }
svg.graphique { width:100%; height:auto; max-height:340px; display:block; margin-top:8px; }
svg.graphique .axe { fill:var(--doux); font-size:14px; } svg.graphique .val { fill:var(--texte); font-size:15px; font-weight:600; }
svg.graphique .zero { stroke:var(--bord-champ); stroke-width:1; }
.legende { display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; color:var(--doux); font-size:13px; margin:6px 0 0; }
ol.pourquoi { margin:12px 0 0; padding-left:20px; display:flex; flex-direction:column; gap:8px; }
ol.pourquoi .effet { display:inline-block; min-width:96px; font-weight:700; font-variant-numeric:tabular-nums; }
.plus { color:#FF9F80; } .moins { color:#7FDCA4; }
.chiffres small { margin-top:4px; font-size:12px; }
.message-court { color:#FFB86B; font-size:12px; white-space:nowrap; }
.echelle-classes { display:flex; flex-direction:column; gap:3px; margin:4px 0 12px; max-width:560px; }
.classe-ligne { display:flex; align-items:center; gap:8px; }
.classe-barre { display:flex; align-items:center; justify-content:space-between; height:24px; padding:0 8px; color:#fff; font-size:12px; clip-path:polygon(0 0, calc(100% - 10px) 0, 100% 50%, calc(100% - 10px) 100%, 0 100%); padding-right:16px; box-sizing:border-box; }
.classe-barre strong { font-size:16px; }
.classe-moi .classe-barre { height:34px; font-weight:600; }
.classe-repere { color:#fff; padding:4px 10px 4px 14px; border-radius:3px; white-space:nowrap; font-size:13px; clip-path:polygon(10px 0, 100% 0, 100% 100%, 10px 100%, 0 50%); }
.classe-repere strong { font-size:16px; }
.barre-part { display:inline-block; width:80px; height:8px; border-radius:4px; background:var(--bord); vertical-align:middle; overflow:hidden; margin-right:6px; }
.rubrique-visee { outline:2px solid var(--accent); outline-offset:4px; border-radius:8px; transition:outline-color .6s; }
.barre-part span { display:block; height:100%; background:#FF8A3D; }
table.evenements tr.cliquable { cursor:pointer; } table.evenements tr.cliquable:hover, table.evenements tr.actif { background:#1F232C; }
@media (prefers-reduced-motion: reduce) { .roue { animation-duration:2.4s; } }
button.danger { color:var(--rouge); } button.petit { min-height:34px; padding:0 12px; } button.lien { border:0; background:transparent; text-decoration:none; margin-left:auto; } button.lien:hover { color:#FFD0AE; }
button.icone { width:40px; padding:0; color:var(--rouge); background:transparent; border-color:transparent; } button.ajout { border:1px dashed #4A4036; background:transparent; color:var(--accent-texte); width:100%; margin-top:6px; font-weight:600; }
.carte { background:var(--carte); border:1px solid var(--bord); border-radius:20px; padding:20px; }
.deux-colonnes { display:flex; gap:18px; flex-wrap:wrap; align-items:flex-start; } .liste { flex:1 1 260px; max-width:330px; display:flex; flex-direction:column; gap:8px; }
.pile { flex:999 1 560px; min-width:0; display:flex; flex-direction:column; gap:18px; } .grille2 { display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:18px; }
.grille3 { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:14px; margin-top:12px; }
.ligne { display:flex; align-items:center; gap:10px; flex-wrap:wrap; justify-content:space-between; }
.element { display:flex; flex-direction:column; align-items:stretch; gap:8px; text-align:left; padding:12px 14px; min-height:auto; border-radius:16px; }
.element { background:transparent; border-color:var(--bord); } .element.actif { border-color:var(--accent); background:var(--accent-fond); } .element small { color:var(--doux); }
.element.zone { flex-direction:row; align-items:center; gap:10px; padding:10px 12px; border-radius:14px; border-color:transparent; }
.element.zone.actif { border-color:var(--accent); } .element.zone.exclu { opacity:.6; } .nom-zone { flex:1; } .element.zone.actif .nom-zone { font-weight:600; }
.point { width:10px; height:10px; border-radius:50%; flex:none; box-sizing:border-box; }
.cap { font-size:12px; font-weight:600; color:var(--doux); letter-spacing:.06em; text-transform:uppercase; padding:10px 10px 4px; }
.statut { color:var(--accent-texte); font-size:12px; }
input, select { font:inherit; font-size:15px; min-height:40px; padding:0 10px; border-radius:12px; border:1px solid var(--bord-champ); background:var(--fond); color:var(--texte); }
input:focus-visible, select:focus-visible, button:focus-visible { outline:2px solid var(--accent); outline-offset:1px; }
input[type=number] { width:84px; }
select { max-width:100%; text-overflow:ellipsis; } .ligne > select { flex:1 1 200px; min-width:0; }
.carte, .carte-interne { min-width:0; overflow-wrap:anywhere; } .aide ul { margin:6px 0; padding-left:20px; } .aide p { margin:4px 0; } input[type=checkbox] { min-height:auto; width:18px; height:18px; accent-color:var(--accent); }
.champ { display:flex; align-items:center; gap:8px; margin:6px 0; } .champ.col { flex-direction:column; align-items:stretch; } .champ.grand { flex:1 1 240px; } .champ.grand input { width:100%; font-size:18px; font-weight:600; }
.ligne-champs { display:flex; flex-wrap:wrap; gap:4px 18px; }
.champ > span { color:var(--doux); font-size:14px; } .liste-champs .champ span { min-width:90px; }
.manques { margin:8px 0 12px; padding:8px 12px; border-left:3px solid var(--accent); } .manques ul { margin:4px 0 0; padding-left:20px; font-size:13px; }
.bloc-quotidien { border-top:1px solid var(--bord, #ddd); padding-top:8px; margin-top:8px; } .bloc-quotidien h4 { margin:4px 0; }
.liste-cachee { position:absolute !important; width:1px !important; height:1px !important; min-height:0 !important; padding:0 !important; border:0 !important; overflow:hidden; clip:rect(0 0 0 0); }
.liste-recherche { position:relative; flex:1 1 200px; min-width:0; max-width:100%; }
.liste-bouton { width:100%; display:flex; align-items:center; justify-content:space-between; gap:8px; text-align:left; background:var(--fond); font-size:15px; padding:0 12px; }
.liste-bouton span { white-space:normal; overflow-wrap:anywhere; line-height:1.25; padding:7px 0; } /* 0.24.1 : texte complet, sur deux lignes si besoin */ .liste-bouton svg { flex:none; color:var(--doux); }
.liste-bouton[aria-expanded="true"] { border-color:var(--accent); }
.liste-recherche.effacable .liste-bouton { padding-right:44px; }
.champ.col .liste-recherche { flex:none; width:100%; }
.saisie-unite { gap:8px; align-items:center; } .saisie-unite input { width:90px; } .saisie-unite > span { color:var(--doux); font-size:14px; } .court-heure { width:130px; }
.liste-effacer { position:absolute; right:6px; top:50%; transform:translateY(-50%); min-height:28px; width:28px; padding:0; border:0; border-radius:8px; background:transparent; color:var(--doux); font-size:13px; }
.liste-effacer:hover { color:var(--rouge); background:#232833; }
.liste-panneau { position:absolute; z-index:20; top:calc(100% + 4px); left:0; min-width:100%; width:max-content; max-width:min(520px, 90vw); background:var(--carte); border:1px solid var(--bord-champ); border-radius:14px; box-shadow:0 12px 28px rgba(0,0,0,.45); overflow:hidden; }
.liste-zone { display:flex; align-items:center; gap:8px; padding:8px 10px; border-bottom:1px solid var(--bord); color:var(--doux); }
.liste-zone input { flex:1; border:0; min-height:36px; background:transparent; padding:0; font-size:15px; outline:none; }
.liste-panneau ul { list-style:none; margin:0; padding:6px; max-height:300px; overflow:auto; }
.liste-panneau li { padding:8px 10px; border-radius:10px; cursor:pointer; font-size:14px; display:flex; flex-direction:column; }
.liste-panneau li small { font-size:11px; color:var(--tres-doux); } .liste-panneau li.survol { background:#232833; }
.liste-panneau li.choisie { color:var(--accent-texte); font-weight:600; } .liste-panneau li.aucun { color:var(--doux); cursor:default; }
.pastille-alerte { display:inline-block; min-width:18px; padding:0 5px; border-radius:9px; background:var(--accent); color:#1A0F06; font-size:11px; line-height:18px; text-align:center; }
.aide.alerte { color:#B45309; font-weight:600; }
.aide { margin:4px 0; font-size:13px; color:var(--doux); line-height:1.45; } .avertissement { color:var(--accent-texte); font-size:14px; }
.sr { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); }
.puces { display:flex; gap:8px; flex-wrap:wrap; } .puce { border-radius:999px; min-width:56px; background:transparent; color:var(--tres-doux); font-weight:600; font-size:13px; } .puce.active { background:var(--accent-doux); border-color:#4A4036; color:var(--accent-texte); }
.frise { display:flex; width:100%; border-radius:8px; overflow:hidden; background:var(--bord); } .frise.vide { opacity:.4; }
.frise > div { display:flex; align-items:center; padding-left:6px; font-size:11px; font-weight:600; color:#10131A; border-right:1px solid var(--carte); white-space:nowrap; overflow:hidden; }
.semaine, .programme { display:flex; flex-direction:column; gap:6px; margin-top:12px; } .semaine-ligne { display:grid; grid-template-columns:48px 1fr; gap:10px; align-items:center; }
.programme .semaine-ligne { grid-template-columns:48px minmax(180px,260px) 1fr; } .semaine-ligne.inactif { opacity:.3; } .semaine-ligne > span { font-size:13px; color:var(--doux); }
.sous-onglets { margin:0 0 14px; border-radius:14px; }
.liens-rubriques { display:flex; flex-wrap:wrap; gap:6px 22px; margin-top:12px; } .liens-rubriques button.lien { flex:none; width:auto; padding:0; margin-left:0; }
.onglets-jours { display:flex; gap:4px; flex-wrap:wrap; border-bottom:1px solid var(--bord); margin-bottom:12px; }
.onglet-jour { border:0; border-radius:0; background:transparent; border-bottom:2px solid transparent; color:var(--doux); } .onglet-jour.actif { border-bottom-color:var(--accent); color:var(--accent-texte); font-weight:600; }
.frise-jour { position:relative; display:flex; height:64px; border-radius:14px; overflow:hidden; margin:6px 0 4px; }
.frise-jour > div { display:flex; flex-direction:column; justify-content:center; padding-left:10px; box-sizing:border-box; color:#10131A; border-right:2px solid var(--carte); overflow:hidden; white-space:nowrap; }
.frise-jour strong { font-size:18px; } .frise-jour small { font-size:11px; opacity:.85; }
.frise-jour .maintenant { position:absolute; top:0; bottom:0; width:2px; background:#FFFFFF; }
.plages.grille-plages { display:grid; grid-template-columns:repeat(auto-fill,minmax(190px,1fr)); gap:12px; }
.grille-plages .plage { display:flex; background:var(--fond); border:1px solid var(--bord); border-radius:16px; padding:12px; flex-direction:column; align-items:stretch; gap:10px; }
.plage-haut { display:flex; align-items:center; gap:8px; } .plage-haut .aide { flex:1; text-align:right; font-size:12px; color:var(--tres-doux); }
.plage-haut button.icone { min-height:28px; width:28px; }
.plage-bas { display:flex; align-items:center; gap:8px; } .plage-bas .aide { white-space:nowrap; } .arret-plage { display:flex; align-items:center; gap:6px; font-size:13px; white-space:nowrap; } .plage-bas input[type=checkbox] { width:auto; } .plage-bas input[type=time] { width:96px; } .plage-bas input[type=number] { width:64px; }
.grille-plages .erreur-champ { padding-left:0; }
.ajout-plage { margin:0; min-height:108px; border-radius:16px; }
.plages { display:flex; flex-direction:column; gap:10px; margin:14px 0 6px; } .plage { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.pastille { width:12px; height:12px; border-radius:50%; } .erreur-champ { flex-basis:100%; color:var(--rouge); font-size:13px; padding-left:22px; }
table { width:100%; border-collapse:collapse; margin-top:8px; } th, td { text-align:left; padding:8px 6px; border-bottom:1px solid var(--bord); font-size:14px; } th { color:var(--doux); font-weight:600; }
.message { padding:12px 16px; border-radius:14px; font-size:14px; } .message.ok { background:rgba(61,214,140,.14); } .message.erreur { background:rgba(229,72,77,.16); } .message.info { background:var(--accent-doux); }
.indicateur { font-size:14px; font-weight:600; padding:8px 14px; border-radius:999px; } .indicateur.ok { color:#3DD68C; background:rgba(61,214,140,.12); }
.indicateur.attente { color:var(--accent-texte); background:var(--accent-doux); }
.verrouille { opacity:.45; cursor:not-allowed; }
table.entites td { vertical-align:top; } table.entites .etat-entite { white-space:nowrap; font-variant-numeric:tabular-nums; }
table.entites tr.groupe-entites th { padding-top:16px; color:var(--texte); font-size:15px; }
.lien-entite { background:none; border:none; padding:0; color:var(--accent-texte); font:inherit; font-weight:600; cursor:pointer; text-align:left; }
.lien-entite:hover { text-decoration:underline; }
.bandeau-droits { margin-top:10px; }
[data-rubrique="droits"] .liste-recherche, [data-rubrique="droits"] select { max-width:320px; }
.barre-enregistrement { position:sticky; bottom:0; z-index:5; display:flex; align-items:center; justify-content:space-between; gap:14px; flex-wrap:wrap;
  margin:0 auto; max-width:1400px; padding:14px 24px; background:var(--carte); border-top:3px solid var(--accent); box-shadow:0 -6px 18px rgba(0,0,0,.25); }
.barre-enregistrement span { display:block; font-size:13px; color:var(--doux); }
.page { padding-bottom:32px; }
table.etats td { padding:4px 6px; vertical-align:middle; } table.etats select { min-width:160px; }
.puce-capteur { display:inline-flex; align-items:center; gap:6px; border:1px solid var(--bord); border-radius:999px; padding:2px 4px 2px 12px; font-size:13px; }
.puce-capteur.ouvert { border-color:var(--accent); color:var(--accent); } .puce-capteur button { min-height:28px; width:28px; }
.defilement { overflow-x:auto; } tr[draggable] { cursor:grab; } tr.glisse { opacity:.4; }
tr.depot-avant td { box-shadow: inset 0 3px 0 var(--accent); } tr.depot-apres td { box-shadow: inset 0 -3px 0 var(--accent); }
.poignee { white-space:nowrap; } .rang { font-weight:600; margin-right:4px; } .fleches button { min-height:28px; width:28px; } table.cascade td { vertical-align:top; } table.cascade input[type=number] { width:70px; } tr.inactif { opacity:.55; }
input.court { width:140px; } .ligne.gauche { justify-content:flex-start; }
.heures-retour { display:grid; grid-template-columns:repeat(auto-fill,minmax(92px,1fr)); gap:6px; } .jour-heure input { width:100%; }
details { margin-top:10px; } summary { cursor:pointer; color:var(--doux); font-size:14px; padding:6px 0; }
.carte.alerte { border-color:var(--accent); color:var(--accent); }
.carte-interne { border:1px solid var(--bord); border-radius:16px; padding:12px 14px; margin:10px 0; }
.saison { min-width:90px; color:var(--doux); font-size:14px; } .grille-tempo td, .grille-tempo th { padding:4px 8px; }
.a-propos { display:flex; flex-direction:column; gap:18px; }
.identite { display:flex; gap:20px; align-items:flex-start; } .identite h2 { margin:0; font-size:24px; } .identite p { margin:6px 0; }
.logo.grand { width:72px; height:72px; border-radius:20px; }
.sous-titre { color:var(--doux); }
.pastilles-a-propos { display:flex; gap:8px; flex-wrap:wrap; } .pastilles-a-propos span { font-size:12px; padding:5px 10px; border-radius:999px; background:#232833; color:var(--doux); }
.pastilles-a-propos .pastille-version { background:var(--accent-doux); color:var(--accent-texte); font-weight:600; }
.chiffres { display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin-bottom:14px; }
.chiffres div { background:var(--fond); border:1px solid var(--bord); border-radius:14px; padding:12px; display:flex; flex-direction:column; }
.chiffres strong { font-size:24px; color:var(--accent-texte); } .chiffres span { font-size:12px; color:var(--doux); }
table.langages { width:100%; border-collapse:collapse; font-size:14px; } table.langages th { text-align:left; font-size:12px; color:var(--doux); font-weight:600; padding:6px 8px; }
table.langages td { padding:6px 8px; border-top:1px solid var(--bord); } .barre-cellule { width:40%; }
.barre { display:block; height:8px; border-radius:4px; background:var(--accent); }
dl.installation { display:grid; grid-template-columns:auto 1fr; gap:8px 16px; margin:0; font-size:14px; } dl.installation dt { color:var(--doux); } dl.installation dd { margin:0; font-weight:600; }
.fonctionnalites { display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:14px; }
.fonctionnalites ul { margin:0; padding-left:18px; font-size:14px; line-height:1.5; color:var(--texte); } .fonctionnalites li { margin:2px 0; }
.chiffres-stock { grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); }
.chiffres-stock .alerte strong { color:var(--rouge); }
.coches-thermostats { display:flex; flex-direction:column; gap:2px; }
.grille-prix { grid-template-columns:64px 1fr 1fr; } .grille-prix input { width:100px; }
.decision { background:var(--accent-doux); padding:10px 14px; border-radius:12px; font-size:14px; }
.conditions { display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:14px; margin-top:10px; }
.cond { background:var(--fond); border:1px solid var(--bord); border-radius:16px; padding:16px; display:flex; flex-direction:column; gap:10px; min-width:0; }
.cond-large { grid-column:1 / -1; } .cond h3 { margin:4px 0 0; } .titre-cond { font-weight:600; font-size:15px; margin:0; } .titre-cond span { color:var(--texte); font-size:15px; }
.titre-section { margin-top:0; }
.grille-tempo { display:grid; grid-template-columns:64px 1fr 1fr; gap:8px; align-items:center; } .grille-tempo .cap { padding:0; font-size:11px; }
.tempo-nom { font-size:13px; font-weight:600; } .tempo-nom.tempo-bleu { color:#7FB2FF; } .tempo-nom.tempo-rouge { color:#FF8F8F; }
.bascule-tempo { height:34px; border-radius:10px; display:flex; align-items:center; justify-content:center; font-size:13px; font-weight:600; cursor:pointer; position:relative; }
.bascule-tempo.actif.tempo-bleu { background:#1F3A66; color:#CFE1FF; } .bascule-tempo.actif.tempo-blanc { background:#3A3F4A; color:#F2F3F5; } .bascule-tempo.actif.tempo-rouge { background:#5A2222; color:#FFD6D6; }
.bascule-tempo.coupe { border:1px dashed var(--bord-champ); color:var(--doux); font-weight:400; } .bascule-tempo.coupe.tempo-rouge { border-color:#5A2222; } .bascule-tempo.coupe.tempo-bleu { border-color:#1F3A66; }
.bascule-tempo.grise { opacity:.4; cursor:default; } .bascule-tempo:focus-within { outline:2px solid var(--accent); }
.plage-temp { display:flex; align-items:center; gap:8px; flex-wrap:wrap; } .grille-cycles { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:4px 12px; }
.grille-cycles input[type=number] { width:70px; } .grille-cycles .champ { white-space:nowrap; }
.grille-cycles .champ span { min-width:80px; }
@media (max-width:600px) { .page { padding:12px; } .programme .semaine-ligne { grid-template-columns:40px 1fr; } .programme .frise { grid-column:1 / -1; } }
`;

// Une nouvelle version chargée sans recharger la page ne peut pas redéfinir l'élément :
// l'ancienne reste active et affiche l'avertissement de version.
if (!customElements.get("chauffage-sur-mesure-panneau")) {
  customElements.define("chauffage-sur-mesure-panneau", ChauffageSurMesurePanneau);
}
