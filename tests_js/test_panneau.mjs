/**
 * Test du panneau dans un navigateur simulé (jsdom).
 * Lancement depuis la racine du dossier : npm install jsdom puis node tests_js/test_panneau.mjs
 */
import { JSDOM } from "jsdom";
import fs from "fs";
import { VirtualConsole } from "jsdom";
const virtualConsole = new VirtualConsole();
const erreurs = [];
virtualConsole.on("jsdomError", (e) => { erreurs.push(e); console.error(e.message); });
virtualConsole.on("error", (e) => console.error(e));
const dom = new JSDOM(`<!DOCTYPE html><body></body>`, { url: "http://localhost/chauffage-sur-mesure", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole });
const w = dom.window;
w.confirm = () => true;
w.structuredClone = (o) => JSON.parse(JSON.stringify(o));
let conf = JSON.parse(fs.readFileSync("./tests_js/configuration_exemple.json"));
let enregistre = null;
let hass = {
  // Pièces Home Assistant : le poêle par son entité, le radiateur par son appareil
  areas: { salon: { area_id: "salon", name: "Salon" }, bureau: { area_id: "bureau", name: "Bureau" } },
  devices: { d1: { id: "d1", area_id: "bureau" } },
  entities: { "climate.poele_salon": { area_id: "salon" }, "climate.radiateur_bureau": { device_id: "d1" } },
  states: {
    // 15 interrupteurs : liste « Ajouter un relais » assez longue pour avoir sa zone de recherche
    ...Object.fromEntries(Array.from({ length: 15 }, (_, i) => [`switch.prise_${i}`, { state: "off", attributes: { friendly_name: i === 7 ? "Cumulus" : `Prise ${i}` } }])),
    "climate.poele_salon": { state: "heat", attributes: { friendly_name: "Poele salon", current_temperature: 21.5, temperature: 20, target_temp_step: 0.5 } },
    "climate.radiateur_bureau": { state: "heat", attributes: { friendly_name: "Radiateur bureau", current_temperature: 13.8, temperature: 20 } },
    "climate.nouveau": { state: "off", attributes: { friendly_name: "Nouveau thermostat" } },
    "sensor.saison": { state: "winter", attributes: {} },
    "person.eric": { state: "home", attributes: { friendly_name: "Eric" } },
    "sensor.maison_distance_avec_eric": { state: "2", attributes: { friendly_name: "Distance Eric", unit_of_measurement: "km" } },
    "sensor.distance_invite": { state: "300", attributes: { friendly_name: "Distance invité", unit_of_measurement: "m" } },
    "binary_sensor.fenetre_salon": { state: "off", attributes: { friendly_name: "Fenêtre salon", device_class: "window" } },
    "input_datetime.simu_heure_planning": { state: "2026-12-16 06:25:00", attributes: { friendly_name: "Simu heure planning", has_date: true, has_time: true } },
    "binary_sensor.porte_entree": { state: "on", attributes: { friendly_name: "Porte entrée", device_class: "door" } },
    "sensor.reseau": { state: "-1200", attributes: { friendly_name: "Réseau", unit_of_measurement: "W" } },
    "switch.chauffe_eau": { state: "off", attributes: { friendly_name: "Chauffe-eau" } },
    "select.fil_pilote_salon": { state: "comfort", attributes: { friendly_name: "Fil pilote salon", options: ["comfort", "eco", "frost_protection", "off"] } },
    "input_select.simu_interrupteur": { state: "auto", attributes: { friendly_name: "Simu interrupteur", options: ["auto", "force", "invite"] } },
    "sensor.temperature_exterieure": { state: "8", attributes: { device_class: "temperature" } },
  },
  callWS: async (msg) => {
    if (msg.type === "chauffage_sur_mesure/lire") return { configuration: conf, saison: "winter", modes: { effectif: "present", demande: "automatique" }, decisions: { "climate.poele_salon": { hvac_mode: "heat", consigne: 20, raison: "Planning Semaine hiver, plage 18h00" } }, journal: [{ date: new Date().toISOString(), entite: "climate.poele_salon", texte: "heat 20 °C" }] };
    if (msg.type === "chauffage_sur_mesure/a_propos") return { version: "9.9.9", version_home_assistant: "2026.12.1", total: { fichiers: 30, lignes: 12000, code: 10500 },
      langages: { Python: { fichiers: 20, lignes: 6000, code: 5200 }, JavaScript: { fichiers: 2, lignes: 5500, code: 5100 } },
      installation: { chauffages: 3, chauffages_geres: 2, relais: 1, plannings: 4, programmes: 2, modeles: 3, personnes: 2, entrees_journal: 12 },
      entites: [
        { entity_id: "select.chauffage_sur_mesure_mode", nom: "Mode", domaine: "select", etat: "Automatique", unite: null, groupe: "Maison", commentaire: "Mode demandé.", desactivee: false },
        { entity_id: "sensor.chauffage_sur_mesure_prevision_solaire_4_h", nom: "Prévision solaire 4 h", domaine: "sensor", etat: "5.5", unite: "kWh", groupe: "Solaire et prévision", commentaire: "Production attendue.", desactivee: false },
      ] };
    if (msg.type === "chauffage_sur_mesure/enregistrer") { enregistre = msg.configuration; conf = structuredClone(msg.configuration); return { ok: true }; }
    if (msg.type === "config/auth/list") return [
      { id: "u_admin", name: "Eric", username: "eric", group_ids: ["system-admin"], system_generated: false, is_active: true },
      { id: "u_isa", name: "Camille", username: "camille", group_ids: ["system-users"], system_generated: false, is_active: true },
      { id: "u_sys", name: "Supervisor", group_ids: ["system-admin"], system_generated: true, is_active: true },
    ];
  },
};
w.eval(fs.readFileSync("./custom_components/chauffage_sur_mesure/frontend/panneau.js", "utf8"));
const el = w.document.createElement("chauffage-sur-mesure-panneau");
w.document.body.appendChild(el);
el.hass = hass;
await new Promise((r) => setTimeout(r, 50));
const root = el.shadowRoot;
// Onglet Surplus solaire (0.16.5) : un élément absent est cherché dans les autres sous-onglets
const trouver = (sel) => {
  let e = root.querySelector(sel);
  if (e || !root.querySelector('.onglet-jour[data-action="solaire-vue"]')) return e;
  for (const v of ["etat", "source", "cascade", "chauffe_eau", "prevision"]) {
    root.querySelector(`.onglet-jour[data-action="solaire-vue"][data-valeur="${v}"]`).click();
    e = root.querySelector(sel);
    if (e) return e;
  }
  return null;
};
const clic = (sel) => { const b = trouver(sel); if (!b) throw new Error("absent: " + sel); b.click(); };
const change = (sel, v) => { const i = trouver(sel); if (!i) throw new Error("absent: " + sel); if (i.type === "checkbox") i.checked = v; else i.value = v; i.dispatchEvent(new w.Event("change", { bubbles: true })); };
const ok = (c, m) => { if (!c) throw new Error("ÉCHEC " + m); console.log("ok", m); };

ok(root.textContent.includes("Semaine hiver"), "onglet plannings affiché");
ok(root.textContent.includes("Tout est enregistré"), "indicateur : tout est enregistré");
ok(!root.querySelector(".barre-enregistrement"), "pas de barre sans modification");
// Onglet À propos (0.8.2)
root.querySelector('[data-action="onglet"][data-valeur="a_propos"]').click();
await new Promise((r) => setTimeout(r, 20));
ok(root.textContent.includes("Version 9.9.9") && root.textContent.includes("Claude") && root.textContent.includes("Eric"), "À propos : version, auteur et assistant");
ok(/10\s500/.test(root.textContent) && root.querySelectorAll("table.langages tbody tr").length === 2, "À propos : lignes de code par langage");
ok(root.textContent.includes("2 gérés sur 3") && root.textContent.includes("Fonctionnalités"), "À propos : installation et fonctionnalités");
{ // 0.19.1 : entités créées par l'intégration, groupées, avec état et commentaire
  const section = root.querySelector('[data-rubrique="entites"]');
  ok(section && section.querySelectorAll("tr.groupe-entites").length === 2 && section.textContent.includes("5,5 kWh")
    && section.textContent.includes("Production attendue."), "À propos : entités, état et commentaire");
  let ouverte = null;
  el.addEventListener("hass-more-info", (e) => { ouverte = e.detail.entityId; }, { once: true });
  section.querySelector('[data-action="ouvrir-entite"]').click();
  ok(ouverte === "select.chauffage_sur_mesure_mode", "À propos : clic sur une entité ouvre sa fiche");
}
// 0.16.0 : onglet Analyse (calcul à la demande, pourquoi, graphiques, événements)
{
  const appels = [];
  const ancienWS = hass.callWS;
  const ev = { type: "fenetre", piece: "climate.salon", piece_nom: "Salon", debut: "2026-12-22T14:05:00+01:00", fin: "2026-12-22T14:30:00+01:00", minutes: 25, t_debut: 20.1, t_fin: 17.4, kwh: 0.6, chauffages: ["climate.salon"] };
  const resultat = {
    debut: "2026-12-18T00:00:00+01:00", fin: "2026-12-25T00:00:00+01:00", debut_reference: "2026-12-11T00:00:00+01:00", fin_reference: "2026-12-18T00:00:00+01:00",
    etudiee: { heures: 168, chaleur_kwh: 410, achat_kwh: 470, combustibles_kwh: 455, eur_elec: 2.4, dju: 60, kwh_par_dju: 6.8, t_int: 19.2, t_ext: 9.4,
      jours: [{ j: "2026-12-18", chaleur_kwh: 55, dju: 8, t_ext: 10 }, { j: "2026-12-19", chaleur_kwh: 62, dju: 9.5, t_ext: 8.5 }] },
    reference: { heures: 168, chaleur_kwh: 380, achat_kwh: 440, combustibles_kwh: 430, eur_elec: 2.1, dju: 52, kwh_par_dju: 7.3, t_int: 19.0, t_ext: 10.6 },
    decomposition: { possible: true, reference_kwh: 380, etudiee_kwh: 410, ecart_kwh: 30, effets: [
      { cause: "climat", kwh: 24 }, { cause: "manuel", kwh: 3 }, { cause: "planning", kwh: 2 }, { cause: "fenetres", kwh: 0.6 }, { cause: "reste", kwh: 0.4 }] },
    pourquoi: [{ cause: "climat", kwh: 24, signe: "+24 kWh", texte: "Plus froid : 1,2 °C de moins dehors en moyenne" },
      { cause: "reste", kwh: 0.4, signe: "+0,4 kWh", texte: "Non expliqué : 0 % — faible, rien à signaler" }],
    deperditions: { jours: 5, statut: "apprentissage", jours_soleil: 0, w_par_c: 320, bas: 290, haut: 350, w_par_c_m2: 1.9 }, surface_m2: 168,
    performance: { possible: true, dju: 27, dju_saison: 2300, dju_min: 10, coef_ep_elec: 1.9, coef_ep_elec_auto: true, coef_ep_combustible: 1,
      seuils: [70, 110, 180, 250, 330, 420], chaleur_kwh_m2: 97.7, finale_kwh_m2: 111.3, primaire_kwh_m2: 117.5, classe: "C" },
    evenements: [ev, { type: "mode", debut: "2026-12-20T08:00:00+01:00", de: "present", vers: "absent" }],
  };
  let libererAnalyse;
  hass.callWS = async (msg) => {
    if (msg.type === "chauffage_sur_mesure/analyse") { appels.push(msg); await new Promise((r) => { libererAnalyse = r; }); return resultat; }
    if (msg.type === "chauffage_sur_mesure/analyse_evenement") { appels.push(msg); return { debut: "2026-12-22T13:05:00+01:00", fin: "2026-12-22T16:30:00+01:00",
      piece: [["2026-12-22T13:05:00+01:00", 20.1, null, null, 0, null], ["2026-12-22T14:30:00+01:00", 17.4, null, null, 0, null], ["2026-12-22T16:00:00+01:00", 20.0, null, null, 0, null]],
      chauffages: { "climate.salon": [["2026-12-22T13:05:00+01:00", 20.1, 20, 200, 0, "planning"], ["2026-12-22T14:30:00+01:00", 17.4, 20, 1500, 0, "planning"]] },
      exterieur: [["2026-12-22T13:00:00+01:00", 8], ["2026-12-22T16:00:00+01:00", 7]] }; }
    return ancienWS(msg);
  };
  clic('[data-action="onglet"][data-valeur="analyse"]');
  await new Promise((r) => setTimeout(r, 20));
  const bouton = root.querySelector('[data-action="analyser"]');
  ok(bouton.disabled && bouton.querySelector(".roue"), "analyse : bouton animé pendant le calcul");
  ok(appels.length === 1 && /T00:00$/.test(appels[0].debut) && appels[0].reference === "precedente", "analyse lancée à l'ouverture (7 jours)");
  libererAnalyse();
  await new Promise((r) => setTimeout(r, 20));
  ok(root.textContent.includes("Pourquoi cet écart") && root.textContent.includes("Plus froid"), "analyse : pourquoi affiché");
  ok(root.querySelectorAll("svg.graphique").length >= 2, "analyse : cascade et graphique des jours");
  ok(root.textContent.includes("320 W/°C") && root.textContent.includes("1,9 W/°C·m²"), "analyse : déperditions");
  clic('tr[data-action="analyse-evenement"][data-index="0"]');
  await new Promise((r) => setTimeout(r, 20));
  ok(appels.at(-1).type === "chauffage_sur_mesure/analyse_evenement" && root.querySelectorAll("svg.graphique").length >= 3, "événement : courbes affichées");
  ok(root.textContent.includes("ouverture (fenêtre, porte)"), "événement : légende");
  // 0.24.0 : repère de performance
  ok(root.textContent.includes("Repère de performance") && root.querySelectorAll(".classe-ligne").length === 7, "performance : échelle A à G");
  ok(root.querySelector(".classe-moi")?.textContent.includes("C") && root.querySelector(".classe-repere")?.textContent.includes("118"), "performance : classe et valeur de la maison");
  ok(root.querySelector(".classe-barre").style.background.includes("0, 156, 109") || root.querySelector(".classe-barre").getAttribute("style").includes("#009C6D"), "performance : A en vert");
  // 0.23.0 : simulateur de coût
  ok(root.textContent.includes("Simulateur de coût") && root.querySelector('[data-champ="simulation"][data-cle="ecart"]'), "simulateur : carte affichée");
  const appelWS = hass.callWS;
  let simulation;
  hass.callWS = async (msg) => {
    if (msg.type === "chauffage_sur_mesure/simuler") { simulation = msg; return { possible: true, ecart: -1, piece: "", heures: 168, heures_touchees: 160,
      deperdition_w_par_c: 320, source_deperdition: "periode", pct: -6.2,
      simule: { chaleur_kwh: -51.2, achat_elec_kwh: -2.1, eur_elec: -0.42, eur: -4.8, stocks: { pellets: { quantite: -11, eur: -4.38 } } },
      reel: { chaleur_kwh: 410, achat_elec_kwh: 12, eur_elec: 2.4, eur: 77.4, stocks: { pellets: { quantite: 190, eur: 75 } } },
      pieces: [{ id: "salon", nom: "Salon", chaleur_kwh: -40, eur: -3.9 }, { id: "chambre", nom: "Chambre", chaleur_kwh: -11.2, eur: -0.9 }] }; }
    return appelWS(msg);
  };
  change('[data-champ="simulation"][data-cle="ecart"]', "-1.5");
  clic('[data-action="simuler"]');
  await new Promise((r) => setTimeout(r, 20));
  ok(simulation && simulation.ecart === -1.5 && /T00:00$/.test(simulation.debut) && simulation.piece === "", "simulateur : appel avec l'écart et la période");
  ok(root.textContent.includes("−4,8 €") && root.textContent.includes("−11 kg") && root.textContent.includes("Chambre"), "simulateur : résultat en euros, en kg et par pièce");
  hass.callWS = ancienWS;
  clic('[data-action="onglet"][data-valeur="a_propos"]');
}
// 0.14.0 : enregistreur d'analyse
ok(root.textContent.includes("Enregistreur d'analyse") && root.querySelector('[data-champ="enregistreur"]'), "À propos : enregistreur d'analyse");
change('[data-champ="enregistreur"]', "21");
// 0.14.1 : calcul à la demande — bouton animé et désactivé, second clic ignoré
{
  let appels = 0;
  let liberer;
  el._etat.enregistreur = { lignes: 5 };
  const ancienWS = hass.callWS;
  hass.callWS = async (msg) => {
    if (msg.type !== "chauffage_sur_mesure/exporter") return ancienWS(msg);
    appels += 1;
    await new Promise((r) => { liberer = r; });
    return { csv: "instant\n", lignes: 0 };
  };
  w.URL.createObjectURL ??= () => "blob:x";
  w.URL.revokeObjectURL ??= () => {};
  w.HTMLAnchorElement.prototype.click = () => {}; // jsdom : pas de téléchargement réel
  el._rendre();
  clic('[data-action="exporter-enregistreur"]');
  await new Promise((r) => setTimeout(r, 10));
  const bouton = root.querySelector('[data-action="exporter-enregistreur"]');
  ok(bouton.disabled && bouton.querySelector(".roue") && bouton.textContent.includes("Préparation"), "calcul en cours : bouton animé et désactivé");
  el._surClic({ target: bouton }); // second clic forcé (bouton désactivé) : ignoré
  await new Promise((r) => setTimeout(r, 10));
  ok(appels === 1, "un seul calcul lancé malgré le second clic");
  liberer();
  await new Promise((r) => setTimeout(r, 10));
  const apres = root.querySelector('[data-action="exporter-enregistreur"]');
  ok(!apres.disabled && !apres.querySelector(".roue"), "résultat reçu : bouton rendu");
  hass.callWS = ancienWS;
}
root.querySelector('[data-action="onglet"][data-valeur="plannings"]').click();
ok(root.querySelectorAll(".plage").length === 5, "5 plages du lundi");
ok(root.querySelector(".frise-jour") && root.querySelectorAll(".grille-plages .plage").length === 5, "jour en grand et plages en cartes");
clic('[data-action="ajouter-plage"]');
ok(root.querySelectorAll(".plage").length === 6, "plage ajoutée");
ok(root.querySelector(".barre-enregistrement")?.textContent.includes("Modifications non enregistrées"), "barre d'enregistrement visible");
ok(root.textContent.includes("Non enregistré"), "indicateur : non enregistré");
change('[data-champ="plage-heure"][data-index="5"]', "20:00");
ok(root.querySelector(".erreur-champ")?.textContent.includes("après"), "erreur heure non croissante affichée");
ok(root.querySelector('[data-action="enregistrer"]').disabled, "enregistrement bloqué par l'erreur");
clic('[data-action="supprimer-plage"][data-index="5"]');
ok(!root.querySelector(".erreur-champ"), "erreur levée après suppression");
// 0.16.7 : plage d'arrêt
change('[data-champ="plage-arret"][data-index="2"]', true);
ok(root.querySelector('[data-champ="plage-temperature"][data-index="2"]').disabled && root.querySelector(".frise-jour").textContent.includes("Arrêt"), "plage d'arrêt : température grisée, « Arrêt » dans la frise");
change('[data-champ="plage-arret"][data-index="2"]', false);
ok(!root.querySelector(".frise-jour").textContent.includes("Arrêt"), "plage d'arrêt décochée");
clic('[data-action="basculer-jour"][data-valeur="5"]');
ok(root.textContent.includes("Samedi"), "samedi ajouté au planning");
clic('[data-action="dupliquer-planning"]');
ok(root.textContent.includes("(copie)"), "planning dupliqué");
clic('[data-action="supprimer-planning"]');
clic('[data-action="choisir-planning"][data-valeur="semaine_hiver"]');
clic('[data-action="supprimer-planning"]');
ok(root.querySelector(".message.erreur")?.textContent.includes("utilisé"), "suppression d'un planning utilisé refusée");
clic('[data-action="onglet"][data-valeur="saisons"]');
ok(root.querySelectorAll('[data-champ="programme-jour"]').length === 7, "programme : 7 jours");
clic('[data-action="onglet"][data-valeur="modeles"]');
ok(root.textContent.includes("Programme saisonnier"), "onglet modèles");
// Chaque liste « Programme saisonnier » propose tous les programmes (ceux de la saison en tête)
for (const saison of ["winter", "spring", "summer", "autumn"]) {
  const options = root.querySelectorAll(`[data-champ="modele-programme"][data-saison="${saison}"] option[value]:not([value=""])`);
  ok(options.length === conf.programmes.length, `tous les programmes proposés (${saison})`);
}
clic('[data-action="onglet"][data-valeur="chauffages"]');
ok([...root.querySelectorAll("aside .cap")].map((e) => e.textContent).join("|").startsWith("Bureau|Salon"), "chauffages regroupés par pièce");
ok(root.textContent.includes("Hiver") && root.querySelector("header nav"), "onglets dans l'entête");
ok(root.textContent.includes("Appliqué en ce moment à") && root.textContent.includes("Raison :"), "décision affichée avec le nom du chauffage");
clic('[data-action="ajouter-chauffage"]');
ok(root.textContent.includes("Nouveau thermostat"), "thermostat ajouté");
change('[data-champ="chauffage"][data-cle="nom"]', "Clim bureau");
// Lot 2 : conditions d'activation et cycles du chauffage ajouté
ok(root.textContent.includes("Conditions d'activation"), "bloc conditions affiché");
ok(root.querySelector('[data-champ="tempo"][data-couleur="rouge"][data-periode="hp"]').disabled, "grille Tempo grisée tant que Tempo n'est pas activé");
change('[data-champ="chauffage"][data-cle="tempo_actif"]', true);
change('[data-champ="tempo"][data-couleur="rouge"][data-periode="hp"]', false);
ok(root.querySelector('[data-champ="tempo"][data-couleur="rouge"][data-periode="hp"]').closest(".bascule-tempo").textContent.includes("Coupé")
  && root.querySelector('[data-champ="tempo"][data-couleur="bleu"][data-periode="hp"]').closest(".bascule-tempo").classList.contains("actif"), "grille Tempo en boutons Actif / Coupé");
// 0.20.0 : chauffage de secours si Tempo est indisponible
ok(root.querySelector('[data-champ="chauffage"][data-cle="tempo_secours"] option[value=""]').textContent.includes("Comme le réglage général"), "Tempo indisponible : réglage général par défaut");
ok(!root.querySelector('[data-champ="chauffage"][data-cle="tempo_secours"]').closest(".champ").textContent.includes("oui") && root.querySelector('[data-champ="chauffage"][data-cle="tempo_secours"]').closest(".champ").classList.contains("col"), "Tempo inconnu : liste pleine largeur, sans valeur interne");
change('[data-champ="chauffage"][data-cle="tempo_secours"]', "oui");
ok(el._chauffage().tempo_secours === true, "Tempo indisponible : chauffage de secours choisi");
change('[data-champ="chauffage"][data-cle="tempo_secours"]', "");
ok(el._chauffage().tempo_secours === null, "Tempo indisponible : retour au réglage général");
change('[data-champ="chauffage"][data-cle="tempo_secours"]', "non");
change('[data-champ="temp-ext"][data-saison="summer"][data-cle="critere"]', "superieur");
change('[data-champ="temp-ext"][data-saison="summer"][data-cle="seuil"]', "26");
change('[data-champ="chauffage"][data-cle="duree_demarrage"]', "15");
// Lot 2 : onglet Présence et modes
clic('[data-action="onglet"][data-valeur="presence"]');
ok(root.textContent.includes("Personnes suivies"), "onglet présence");
// Banc d'essai : l'heure simulée (une entité) doit être enregistrée telle quelle
clic('[data-action="onglet"][data-valeur="general"]');
change('[data-champ="reglage"][data-cle="entite_heure_simulee"]', "input_datetime.simu_heure_planning");
// 0.20.0 : source Tempo intégrée (service en ligne)
ok(root.querySelector('[data-champ="reglage"][data-cle="entite_tempo_couleur"]') && !root.querySelector('[data-champ="reglage-tempo"][data-cle="url"]'), "Tempo : capteurs par défaut");
change('[data-champ="reglage-tempo"][data-cle="source"]', "api");
ok(root.querySelector('[data-champ="reglage-tempo"][data-cle="url"]') && !root.querySelector('[data-champ="reglage"][data-cle="entite_tempo_couleur"]'), "Tempo : réglages du service en ligne");
change('[data-champ="reglage-tempo"][data-cle="offre"]', "octopus_octotempo");
ok(el._config.reglages.tempo.hc_debut === "21:00" && el._config.reglages.tempo.hc_fin === "07:00" && el._config.reglages.tempo.prix_auto === false
  && root.querySelector('[data-champ="reglage-tempo"][data-cle="debut_jour"]').value === "06:00", "Tempo : offre Octopus OctoTempo préremplie");
change('[data-champ="reglage-tempo"][data-cle="offre"]', "perso");
change('[data-champ="reglage-tempo"][data-cle="hc_debut"]', "21:30");
change('[data-champ="reglage-tempo"][data-cle="reessai_min"]', "10");
change('[data-champ="reglage-tempo"][data-cle="prix_auto"]', false);
ok(el._config.reglages.tempo.hc_debut === "21:30" && el._config.reglages.tempo.reessai_min === 10 && el._config.reglages.tempo.prix_auto === false, "Tempo : réglages enregistrés");
change('[data-champ="reglage-tempo"][data-cle="source"]', "capteurs");
clic('[data-action="onglet"][data-valeur="presence"]');
ok(root.querySelector('#nouvelle-personne optgroup[label="Capteurs de distance seuls"]'), "capteur de distance proposé comme personne");
clic('[data-action="ajouter-personne"]');
change('[data-champ="personne"][data-index="0"][data-cle="capteur_distance"]', "sensor.maison_distance_avec_eric");
change('[data-champ="personne"][data-index="0"][data-cle="rayon_km"]', "12");
change('[data-champ="reglage"][data-cle="delai_absence_min"]', "45");
change('#nouvel-interrupteur', "input_select.simu_interrupteur");
clic('[data-action="ajouter-interrupteur"]');
// Chaque état de l'interrupteur a sa ligne « Quand il passe à … → mode »
ok(root.querySelectorAll('[data-champ="interrupteur-etat"][data-index="0"]').length === 3, "une ligne par état de l'interrupteur");
change('[data-champ="interrupteur-etat"][data-index="0"][data-valeur="force"]', "present_force");
change('[data-champ="interrupteur-etat"][data-index="0"][data-valeur="auto"]', "automatique");
change('[data-champ="interrupteur-etat"][data-index="0"][data-valeur="auto"]', "");
ok(root.textContent.includes("n'est pas un état de cet interrupteur"), "action sur un état inexistant signalée");
ok(!root.textContent.includes("input_select.simu_interrupteur"), "nom convivial affiché, pas l'identifiant");
// Lot 4 : type d'interrupteur (bascule -> position de repos à minuit)
change('[data-champ="interrupteur-option"][data-index="0"][data-cle="type"]', "bascule");
ok(root.querySelector('[data-champ="interrupteur-option"][data-index="0"][data-cle="etat_repos"]'), "position de repos proposée pour une bascule");
change('[data-champ="interrupteur-option"][data-index="0"][data-cle="etat_repos"]', "auto");
ok(root.textContent.includes("dure jusqu'à minuit"), "durée du Présent forcé expliquée");
// L'état de l'interrupteur change dans Home Assistant : le panneau le montre sans rechargement
hass = { ...hass, states: { ...hass.states, "input_select.simu_interrupteur": { state: "force", attributes: hass.states["input_select.simu_interrupteur"].attributes } } };
w.document.activeElement?.blur?.();
el.hass = hass;
ok(root.textContent.includes("État actuel : « force »"), "état de l'interrupteur mis à jour en direct");
// Lot 3 : anticipation du retour d'Eric
change('[data-champ="personne"][data-index="0"][data-cle="anticipation"]', true);
change('[data-champ="personne-heure"][data-index="0"][data-jour="0"]', "17:45");
// Lot 3 : ouvertures
clic('[data-action="onglet"][data-valeur="ouvertures"]');
ok(root.textContent.includes("Détection d'ouverture"), "onglet ouvertures");
change('[data-champ="ouv-reglage"][data-cle="actif"]', true);
clic('[data-action="ajouter-ouverture"][data-valeur="climate.poele_salon"]');
ok(root.textContent.includes("Porte entrée · ouvert"), "capteur d'ouverture ajouté");
// Lot 3 : surplus solaire
clic('[data-action="onglet"][data-valeur="solaire"]');
// 0.16.5 : sous-onglets ; « En ce moment » par défaut
ok(root.querySelectorAll('.onglet-jour[data-action="solaire-vue"]').length === 5 && root.textContent.includes("En ce moment")
  && !root.textContent.includes("Source du surplus"), "surplus solaire : sous-onglets, « En ce moment » par défaut");
const vueSolaire = (v) => clic(`.onglet-jour[data-action="solaire-vue"][data-valeur="${v}"]`);
vueSolaire("source");
ok(root.textContent.includes("Source du surplus"), "onglet surplus solaire");
// Listes déroulantes avec recherche intégrée (0.7.1)
{
  const W = el.ownerDocument.defaultView;
  const longue = [...root.querySelectorAll("select[data-champ]")].find((l) => l.options.length >= 8);
  ok(longue, "une liste de 8 choix ou plus existe");
  const boite = longue.nextElementSibling;
  ok(boite?.classList.contains("liste-recherche") && longue.classList.contains("liste-cachee"), "liste remplacée par une liste avec recherche");
  boite.querySelector(".liste-bouton").click();
  ok(!boite.querySelector(".liste-panneau").hidden, "liste ouverte au clic");
  const zone = boite.querySelector(".liste-zone input");
  ok(zone && zone.getAttribute("placeholder") === "Rechercher…", "zone de recherche visible en tête de liste");
  const cible = [...longue.options].find((o) => o.value && !o.selected);
  zone.value = cible.value;
  zone.dispatchEvent(new W.Event("input"));
  const lignes = [...boite.querySelectorAll("li[data-valeur]")];
  ok(lignes.length >= 1 && lignes.every((li) => li.textContent.toLowerCase().includes(cible.value.toLowerCase())), "filtre de la liste");
  const li = lignes.find((x) => x.dataset.valeur === cible.value);
  li.dispatchEvent(new W.MouseEvent("mousedown", { bubbles: true }));
  ok(root.querySelector(`select[data-champ="${longue.dataset.champ}"][data-cle="${longue.dataset.cle}"]`)?.value === cible.value, "choix appliqué à la configuration");
  vueSolaire("cascade");
  const ajout = root.querySelector("#nouveau-relais");
  const boiteAjout = ajout.nextElementSibling;
  boiteAjout.querySelector(".liste-bouton").click();
  const zoneAjout = boiteAjout.querySelector("input");
  zoneAjout.value = "cumul";
  zoneAjout.dispatchEvent(new W.Event("input"));
  zoneAjout.dispatchEvent(new W.KeyboardEvent("keydown", { key: "Enter" }));
  ok(ajout.value === "switch.prise_7" && boiteAjout.querySelector(".liste-bouton").textContent.includes("Cumulus"), "recherche « cumul » + Entrée : Cumulus choisi");
}
change('[data-champ="sol-reglage"][data-cle="actif"]', true);
change('[data-champ="sol-reglage"][data-cle="entite_reseau"]', "sensor.reseau");
// 0.13.0 : priorité avec saut et retour par défaut ; l'ordre strict masque les délais de retour
ok(trouver('[data-champ="sol-reglage"][data-cle="delai_retour_min"]'), "cascade : délai de retour proposé");
change('[data-champ="sol-reglage"][data-cle="marche_min_delogement_min"]', "15");
change('[data-champ="sol-reglage"][data-cle="mode_cascade"]', "strict");
ok(!root.querySelector('[data-champ="sol-reglage"][data-cle="delai_retour_min"]'), "cascade stricte : pas de délai de retour");
change('[data-champ="sol-reglage"][data-cle="mode_cascade"]', "saut");
// 0.13.3 : consigne fixe pendant le surplus ; alerte quand le bonus est à 0 °C
{
  const sel = trouver('[data-champ="sol-part"][data-cle="mode_consigne"]:not([disabled])');
  ok(sel, "cascade : choix de la consigne pendant le surplus");
  const id = sel.dataset.id;
  change(`[data-champ="sol-part"][data-id="${id}"][data-cle="bonus"]`, "0");
  ok(root.textContent.includes("Bonus à 0 °C"), "cascade : alerte bonus à 0");
  change(`[data-champ="sol-part"][data-id="${id}"][data-cle="mode_consigne"]`, "fixe");
  change(`[data-champ="sol-part"][data-id="${id}"][data-cle="consigne_surplus"]`, "21.5");
  ok(!root.querySelector(`[data-champ="sol-part"][data-id="${id}"][data-cle="bonus"]`), "consigne fixe : plus de bonus");
}
// 0.13.1 : surplus lissé et batterie tampon
change('[data-champ="sol-reglage"][data-cle="lissage_min"]', "4");
change('[data-champ="sol-reglage"][data-cle="tampon_soc"]', "90");
change('[data-champ="sol-part"][data-id="climate.radiateur_bureau"][data-cle="participe"]', true);
change('[data-champ="sol-part"][data-id="climate.radiateur_bureau"][data-cle="puissance_w"]', "1250");
change('[data-champ="sol-part"][data-id="climate.radiateur_bureau"][data-cle="leve_conditions"]', true);
change('#nouveau-relais', "switch.chauffe_eau");
clic('[data-action="ajouter-relais"]');
ok(trouver('[data-champ="relais"][data-id="switch.chauffe_eau"]'), "relais ajouté à la cascade");
// Ordre de la cascade : le chauffe-eau (ajouté en dernier) remonte en tête
const lignes = () => [...root.querySelectorAll("tr[data-glisser]")].map((l) => l.dataset.glisser);
ok(lignes().at(-1) === "relais|switch.chauffe_eau", "nouvel équipement en fin de cascade");
for (let i = 0; i < 3 && lignes()[0] !== "relais|switch.chauffe_eau"; i++) clic('[data-action="monter-cascade"][data-valeur="relais|switch.chauffe_eau"]');
ok(lignes()[0] === "relais|switch.chauffe_eau", "chauffe-eau monté en tête");
ok(!root.querySelector('[data-cle="rang"]'), "plus de saisie de rang");
// Autorisation générale : coche « commandé par … » sur chaque ligne (0.8.0)
change('[data-champ="sol-reglage"][data-cle="entite_autorisation"]', "binary_sensor.fenetre_salon");
ok(trouver('[data-cle="suit_autorisation"][data-id="switch.chauffe_eau"]')?.checked, "coche « commandé par » visible, cochée par défaut");
ok(root.textContent.includes("arrêté (interrupteur à off)"), "équipement signalé arrêté quand l'interrupteur est à off");
change('[data-cle="suit_autorisation"][data-id="switch.chauffe_eau"]', false);
change('[data-champ="sol-reglage"][data-cle="entite_autorisation"]', "");
// Section Chauffe-eau (0.8.0) : choix de l'interrupteur, type, rattrapage décalé, indicateur d'eau
ok(root.textContent.includes("Chauffe-eau") && trouver('[data-champ="chauffe-eau"]').value === "", "section Chauffe-eau sans chauffe-eau");
change('[data-champ="chauffe-eau"]', "switch.prise_7");
ok(trouver('[data-champ="relais-quotidien"][data-id="switch.prise_7"][data-cle="duree_h"]').value === "2.5", "Cumulus choisi comme chauffe-eau (2,5 h par défaut)");
// 0.14.3 : forçage du chauffe-eau
{
  ok(trouver('[data-champ="relais"][data-id="switch.prise_7"][data-cle="forcage_min"]').value === "60", "forçage : 60 min par défaut");
  change('[data-champ="relais"][data-id="switch.prise_7"][data-cle="forcage_min"]', "30");
  const envois = [];
  const ancienWS = hass.callWS;
  hass.callWS = async (msg) => {
    if (msg.type !== "chauffage_sur_mesure/forcer") return ancienWS(msg);
    envois.push(msg);
    return { forcages: msg.arreter ? {} : { "switch.prise_7": { fin: new Date(Date.now() + 30 * 60000).toISOString(), restant_min: 30 } } };
  };
  ok(trouver('[data-action="forcer-relais"]').textContent.includes("30 min"), "bouton : durée choisie");
  clic('[data-action="forcer-relais"][data-id="switch.prise_7"]');
  await new Promise((r) => setTimeout(r, 20));
  ok(envois[0]?.duree === 30 && !envois[0].arreter, "forçage demandé pour 30 min");
  ok(root.textContent.includes("Forçage en cours") && trouver('[data-action="arreter-forcage"]'), "forçage en cours affiché");
  clic('[data-action="arreter-forcage"][data-id="switch.prise_7"]');
  await new Promise((r) => setTimeout(r, 20));
  ok(envois[1]?.arreter === true && trouver('[data-action="forcer-relais"]'), "forçage arrêté");
  hass.callWS = ancienWS;
}
change('[data-champ="relais-quotidien"][data-id="switch.prise_7"][data-cle="type_chauffe_eau"]', "thermodynamique");
ok(trouver('[data-champ="relais-quotidien"][data-cle="marche_min_min"]').value === "30", "thermodynamique : marche minimale 30 min proposée");
change('[data-champ="relais-quotidien"][data-id="switch.prise_7"][data-cle="decalage_hc_min"]', "90");
{ // 0.18.3 : début et fin du rattrapage sous le garde-fou (90 min après 22 h = 23:30)
  const t = trouver(".creneau")?.textContent || "";
  ok(t.includes("début 23:30") && t.includes("fin"), "chauffe-eau : début et fin du rattrapage affichés");
}
change('[data-champ="relais-quotidien"][data-id="switch.prise_7"][data-cle="indicateur"]', "sensor.temperature_exterieure");
ok(trouver('[data-champ="relais-quotidien"][data-cle="temperature_max"]'), "sonde : température maximale proposée");
change('[data-champ="relais-quotidien"][data-id="switch.prise_7"][data-cle="indicateur"]', "binary_sensor.fenetre_salon");
ok(trouver('[data-champ="relais-quotidien"][data-cle="indicateur_eau_chaude"]') && !root.querySelector('[data-champ="relais-quotidien"][data-cle="temperature_max"]'), "contact sec : état « eau chaude » proposé");
// Effacer un choix fait par erreur (✕ dans la liste)
{
  const liste = trouver('[data-champ="relais-quotidien"][data-cle="indicateur"]');
  const effacer = liste.nextElementSibling.querySelector(".liste-effacer");
  ok(effacer && !effacer.hidden, "bouton ✕ visible sur une liste facultative remplie");
  effacer.click();
  ok(trouver('[data-champ="relais-quotidien"][data-cle="indicateur"]').value === "", "choix effacé par ✕");
}
// Énergie, étape 1 (0.9.0) : stock de pellets en sacs, prix par sac, consommateur
clic('[data-action="onglet"][data-valeur="energie"]');
// 0.12.2 : l'onglet Énergie s'ouvre sur la synthèse, une rubrique par sous-onglet
ok(root.textContent.includes("Synthèse") && !root.querySelector('[data-champ="electricite"]'), "énergie : synthèse par défaut");
ok(root.querySelectorAll('[data-action="energie-vue"].onglet-jour').length === 6, "énergie : six sous-onglets");
clic('[data-action="energie-vue"][data-valeur="solaire"]');
ok(root.textContent.includes("Gains du surplus solaire") && !root.querySelector('[data-champ="stock"]'), "section des gains solaires seule");
// Prix de l'électricité (0.10.0, sous-onglet 0.12.2) : grille de prix Tempo et prix de base
clic('.onglet-jour[data-action="energie-vue"][data-valeur="prix"]');
change('[data-champ="electricite"][data-couleur="rouge"][data-periode="hp"]', "0.7");
change('[data-champ="electricite"][data-cle="prix_base"]', "0.25");
// Chauffages électriques (0.11.0) : coût compté pour le radiateur du bureau
clic('[data-action="energie-vue"][data-valeur="electrique"]');
change('[data-champ="elec-appareil"][data-id="climate.radiateur_bureau"][data-cle="compter"]', true);
change('[data-champ="elec-appareil"][data-id="climate.radiateur_bureau"][data-cle="puissance_w"]', "1500");
clic('.onglet-jour[data-action="energie-vue"][data-valeur="stocks"]');
clic('[data-action="ajouter-stock"][data-valeur="pellets"]');
ok(root.querySelector('[data-champ="stock"][data-id="pellets"][data-cle="quantite_depart"]'), "stock de pellets ajouté");
change('[data-champ="stock"][data-id="pellets"][data-cle="quantite_depart"]', "138");
change('[data-champ="stock"][data-id="pellets"][data-cle="prix_unitaire"]', "6");
change('[data-champ="stock"][data-id="pellets"][data-cle="fin_saison"]', "2027-05-03");
// 0.25.0 : texte libre du conditionnement échappé (jamais interprété comme du HTML)
change('[data-champ="stock"][data-id="pellets"][data-cle="conditionnement"]', "<img src=x onerror=alert(1)>");
change('[data-champ="stock"][data-id="pellets"][data-cle="conditionnement_qte"]', "15");
ok(!root.querySelector("img[onerror]") && root.textContent.includes("<img src=x onerror=alert(1)>s"), "conditionnement : texte échappé");
change('[data-champ="stock"][data-id="pellets"][data-cle="conditionnement"]', "sac");
change('#nouveau-conso-pellets', "climate.poele_salon");
clic('[data-action="ajouter-consommateur"][data-valeur="pellets"]');
ok(root.querySelector('[data-champ="stock-conso"][data-cle="taux_h"]').value === "1.6", "poêle ajouté au stock, 1,6 kg/h par défaut");
change('[data-champ="stock-conso"][data-cle="declencheur"]', "entite");
ok(root.querySelector('[data-champ="stock-conso"][data-cle="entite"]'), "déclencheur par entité proposé");
change('[data-champ="stock-conso"][data-cle="declencheur"]', "thermostat");
// Un poêle pour plusieurs thermostats : avertissement si chaque thermostat est compté à part
change('#nouveau-conso-pellets', "climate.radiateur_bureau");
clic('[data-action="ajouter-consommateur"][data-valeur="pellets"]');
ok(root.textContent.includes("comptée plusieurs fois"), "avertissement de double comptage");
clic('[data-action="retirer-consommateur"][data-valeur="pellets|1"]');
change('[data-champ="stock-conso"][data-cle="declencheur"]', "thermostats");
change('[data-champ="stock-conso"][data-cle="thermostat"][data-thermostat="climate.radiateur_bureau"]', true);
ok(!root.textContent.includes("comptée plusieurs fois") && root.querySelectorAll('[data-cle="thermostat"]:checked').length === 2, "un consommateur pour deux thermostats");
// État du poêle : taux par état
change('[data-champ="stock-conso"][data-cle="declencheur"]', "etat");
ok(root.querySelector('[data-cle="etat-nom"]').value === "chauffe", "état « chauffe » proposé");
clic('[data-action="ajouter-etat-conso"][data-valeur="pellets|0"]');
change('[data-cle="etat-nom"][data-ligne="1"]', "modulation");
change('[data-cle="etat-taux"][data-ligne="1"]', "0.8");
clic('[data-action="ajouter-livraison"][data-valeur="pellets"]');
change('[data-champ="stock-livraison"][data-cle="quantite"]', "10");
// 0.16.6 : inventaire (stock compté), saisi en sacs
clic('[data-action="ajouter-inventaire"][data-valeur="pellets"]');
change('[data-champ="stock-inventaire"][data-cle="quantite"]', "126");
clic('[data-action="onglet"][data-valeur="solaire"]');
// Prévision solaire (0.12.0)
change('[data-champ="prevision"][data-cle="actif"]', true);
change('[data-champ="prevision"][data-cle="marge_pct"]', "30");
ok(root.querySelector('[data-champ="prevision"][data-cle="entite_production_possible"]'), "prévision : sources proposées");
// 0.12.1 : consommation en puissance de fond (par défaut), bascule en kWh fixes et retour
ok(root.querySelector('[data-champ="prevision"][data-cle="conso_maison_w"]'), "prévision : puissance de fond proposée");
change('[data-champ="prevision"][data-cle="conso_maison_w"]', "650");
change('[data-champ="prevision"][data-cle="mode_conso"]', "journee");
ok(root.querySelector('[data-champ="prevision"][data-cle="conso_maison_kwh"]') && !root.querySelector('[data-champ="prevision"][data-cle="conso_maison_w"]'), "prévision : kWh fixes");
change('[data-champ="prevision"][data-cle="mode_conso"]', "puissance");
// 0.14.1 : maison et bilan (Énergie)
clic('[data-action="onglet"][data-valeur="energie"]');
clic('[data-action="energie-vue"][data-valeur="bilan"]');
ok(root.textContent.includes("Surface habitable chauffée"), "bilan : surface habitable proposée");
change('[data-champ="bilan"][data-cle="surface_m2"]', "120");
change('[data-champ="bilan"][data-cle="rendement_stock|pellets"]', "90");
// 0.14.2 : pièces proposées d'après les zones HA, puis regroupement
el._etat.zones = { "climate.poele_salon": "Salon", "climate.radiateur_bureau": "Bureau" };
el._rendre();
clic('[data-action="proposer-pieces"]');
ok(root.querySelectorAll('[data-champ="bilan-piece"][data-cle="nom"]').length === 2, "pièces proposées depuis les zones");
change('[data-champ="bilan-piece"][data-index="0"][data-cle="surface_m2"]', "25");
change('[data-champ="bilan-chauffage-piece"][data-id="climate.radiateur_bureau"]', "salon");
clic('[data-action="retirer-piece"][data-index="1"]');
ok(root.querySelectorAll('[data-champ="bilan-piece"][data-cle="nom"]').length === 1, "pièce vide retirée après regroupement");
// 0.16.1 : zones du poêle, électricité auxiliaire, apports gratuits
ok(root.textContent.includes("Apports gratuits") && root.textContent.includes("Électricité auxiliaire"), "bilan : apports gratuits et auxiliaires");
change('[data-champ="bilan"][data-cle="zone|pellets|climate.poele_salon"]', true);
ok(root.querySelector('[data-champ="bilan"][data-cle="demande|climate.poele_salon"]'), "zone du poêle : capteur de demande proposé");
clic('[data-action="ajouter-aux"]');
ok(root.querySelector('[data-champ="bilan"][data-cle="aux|0|entite"]'), "compteur auxiliaire ajouté");
change('[data-champ="bilan"][data-cle="part_electromenager"]', "70");
clic('[data-action="onglet"][data-valeur="solaire"]');
// 0.14.0 : prévision courte
change('[data-champ="prevision_courte"][data-cle="actif"]', true);
ok(root.querySelector('[data-champ="prevision_courte"][data-cle="entite_courbe"]'), "prévision courte : courbe proposée");
change('[data-champ="prevision_courte"][data-cle="orientation"]', "220");
// Vacances (0.12.0) : périodes saisies
clic('[data-action="onglet"][data-valeur="presence"]');
change('[data-champ="vacances"][data-cle="actif"]', true);
change('[data-champ="vacances"][data-cle="source"]', "interne");
clic('[data-action="ajouter-periode-vacances"]');
change('[data-champ="vacances-periode"][data-cle="debut"]', "2027-04-26T12:00");
change('[data-champ="vacances-periode"][data-cle="fin"]', "2027-05-31T12:00");
change('[data-champ="vacances"][data-cle="anticipation_h"]', "8");
clic('[data-action="onglet"][data-valeur="solaire"]');
// Lot 3 : actionneur fil pilote du radiateur bureau
clic('[data-action="onglet"][data-valeur="chauffages"]');
clic('[data-action="choisir-chauffage"][data-valeur="climate.radiateur_bureau"]');
change('[data-champ="actionneur"][data-cle="entity_id"]', "select.fil_pilote_salon");
ok(root.querySelector('[data-champ="actionneur"][data-cle="valeur_arret"]').value === "frost_protection", "valeurs fil pilote proposées");
ok(root.querySelector('[data-champ="actionneur"][data-cle="marche"]').value === "chauffe", "fil pilote en marche seulement au-dessus du hors-gel par défaut");
change('[data-champ="chauffage"][data-cle="preavance_min"]', "90");
ok(root.textContent.includes("Suivre le mode Absent") && root.textContent.includes("En service"), "libellés de gestion");
change('[data-champ="chauffage"][data-cle="suit_absence"]', false);
clic('[data-action="onglet"][data-valeur="presence"]');
ok(!root.textContent.includes("Arrêt (maintenance)") && !root.querySelector('[data-champ="interrupteur-etat"] option[value="arret"]'), "Arrêt absent des modes d'interrupteur");
clic('[data-action="onglet"][data-valeur="general"]');
change('[data-champ="reglage"][data-cle="consigne_absence"][data-saison="winter"]', "15.5");
// On quitte le panneau puis on revient : le brouillon est retrouvé
el.remove();
const el2 = w.document.createElement("chauffage-sur-mesure-panneau");
w.document.body.appendChild(el2);
el2.hass = hass;
await new Promise((r) => setTimeout(r, 50));
const root2 = el2.shadowRoot;
ok(root2.textContent.includes("retrouvées") && root2.querySelector(".barre-enregistrement"), "brouillon retrouvé au retour");
const racine = root2;
const clic2 = (sel) => racine.querySelector(sel).click();
clic2('[data-action="onglet"][data-valeur="journal"]');
ok(racine.querySelectorAll("tbody tr").length === 1, "journal");
clic2('[data-action="enregistrer"]');
// Un rafraîchissement arrive pendant l'attente qui suit l'enregistrement (cas réel)
await new Promise((r) => setTimeout(r, 200));
el2._rendre(); // comme le rafraîchissement automatique toutes les 20 s
await new Promise((r) => setTimeout(r, 1700));
ok(!racine.textContent.includes("abandonnées") && racine.textContent.includes("Configuration enregistrée"), "pas de faux message « abandonnées » après un enregistrement");
{
  const ch = enregistre.chauffages.find((c) => c.entity_id === "climate.nouveau");
  ok(ch.tempo_actif && ch.tempo_grille.rouge.hp === false && ch.tempo_grille.rouge.hc === true, "grille Tempo enregistrée");
  ok(ch.temp_ext.summer.critere === "superieur" && ch.temp_ext.summer.seuil === 26, "température extérieure enregistrée");
  ok(ch.duree_demarrage === 15, "cycle de démarrage enregistré");
  const r = enregistre.reglages;
  ok(r.personnes[0].entity_id === "person.eric" && r.personnes[0].rayon_km === 12 && r.personnes[0].capteur_distance === "sensor.maison_distance_avec_eric", "personne enregistrée");
  ok(r.personnes[2]?.entity_id === "sensor.distance_invite" && r.personnes[2].capteur_distance === "sensor.distance_invite", "capteur de distance seul ajouté comme personne");
  ok(r.personnes[0].anticipation && r.personnes[0].heures_retour["0"] === 1065, "anticipation et heure de retour enregistrées");
  ok(r.ouvertures.actif && enregistre.chauffages.find((c) => c.entity_id === "climate.poele_salon").ouvertures.includes("binary_sensor.porte_entree"), "ouverture enregistrée");
  ok(r.solaire.actif && r.solaire.entite_reseau === "sensor.reseau"
    && r.solaire.marche_min_delogement_min === 15 && r.solaire.lissage_min === 4 && r.solaire.tampon_soc === 90, "réglages solaires enregistrés (0.13.x compris)");
  const bureau = enregistre.chauffages.find((c) => c.entity_id === "climate.radiateur_bureau");
  ok(bureau.solaire.participe && bureau.solaire.puissance_w === 1250 && bureau.solaire.leve_conditions, "participation solaire enregistrée");
  ok(bureau.actionneur.entity_id === "select.fil_pilote_salon" && bureau.preavance_min === 90, "actionneur et préavance enregistrés");
  ok(bureau.suit_absence === false, "« Suivre le mode Absent » enregistré");
  const chauffeEau = enregistre.relais.find((x) => x.entity_id === "switch.chauffe_eau");
  ok(chauffeEau && chauffeEau.valeur_marche === "on", "relais enregistré");
  ok(chauffeEau.solaire.rang === 1, "ordre de la cascade enregistré (chauffe-eau rang 1)");
  ok(chauffeEau.solaire.suit_autorisation === false, "chauffe-eau non commandé par l'interrupteur général");
  ok(enregistre.prevision.actif && enregistre.prevision.marge_pct === 30
    && enregistre.prevision.mode_conso === "puissance" && enregistre.prevision.conso_maison_w === 650, "prévision enregistrée");
  ok(enregistre.bilan.zones_combustible.pellets?.includes("climate.poele_salon") && enregistre.bilan.auxiliaires.length === 1
    && Math.abs(enregistre.bilan.part_electromenager - 0.7) < 1e-9, "bilan 0.16.1 enregistré (zones, auxiliaire, apports)");
  ok(enregistre.bilan.surface_m2 === 120 && Math.abs(enregistre.bilan.rendements.pellets - 0.9) < 1e-9
    && enregistre.bilan.pieces.length === 1 && enregistre.bilan.pieces[0].surface_m2 === 25
    && enregistre.bilan.pieces[0].chauffages.includes("climate.radiateur_bureau"), "bilan enregistré (surface, rendement, pièces)");
  ok(enregistre.prevision_courte.actif && enregistre.prevision_courte.orientation === 220 && enregistre.enregistreur_jours === 21, "prévision courte et enregistreur enregistrés");
  ok(enregistre.vacances.actif && enregistre.vacances.source === "interne" && enregistre.vacances.periodes[0].fin === "2027-05-31T12:00"
    && enregistre.vacances.anticipation_h === 8, "vacances enregistrées");
  ok(enregistre.electricite.appareils[0]?.entity_id === "climate.radiateur_bureau" && enregistre.electricite.appareils[0].puissance_w === 1500, "chauffage électrique compté enregistré");
  ok(enregistre.electricite.tarifs.rouge.hp === 0.7 && enregistre.electricite.prix_base === 0.25, "prix du kWh enregistrés");
  const pellets = enregistre.stocks.find((x) => x.id === "pellets");
  ok(pellets.quantite_depart === 2070 && Math.abs(pellets.prix_unitaire - 0.4) < 1e-9 && pellets.fin_saison === "2027-05-03", "stock enregistré en kg, prix au kg");
  ok(pellets.consommateurs[0].entity_id === "climate.poele_salon" && pellets.livraisons[0].quantite === 150, "consommateur et livraison (10 sacs = 150 kg) enregistrés");
  ok(pellets.inventaires.length === 1 && pellets.inventaires[0].quantite === 1890, "inventaire de 126 sacs = 1 890 kg enregistré");
  ok(pellets.consommateurs.length === 1 && pellets.consommateurs[0].declencheur === "etat" && pellets.consommateurs[0].etats.modulation === 0.8
    && pellets.consommateurs[0].thermostats.length === 2, "consommateur unique, taux par état enregistrés");
  const ce = enregistre.relais.find((x) => x.quotidien.chauffe_eau);
  ok(ce.entity_id === "switch.prise_7" && ce.quotidien.type_chauffe_eau === "thermodynamique" && ce.quotidien.decalage_hc_min === 90
    && ce.quotidien.indicateur === "" && ce.solaire.puissance_w === 2500, "chauffe-eau enregistré");
  const rangs = [...enregistre.chauffages, ...enregistre.relais].filter((x) => x.solaire.participe).map((x) => x.solaire.rang).sort((a, b) => a - b);
  ok(rangs.every((r, i) => r === i + 1), "rangs renumérotés 1, 2, 3…");
  ok(r.entite_heure_simulee === "input_datetime.simu_heure_planning", "heure simulée enregistrée");
  ok(r.delai_absence_min === 45, "délai d'absence enregistré");
  ok(r.interrupteurs[0].actions.force === "present_force" && !("auto" in r.interrupteurs[0].actions), "actions d'interrupteur enregistrées (« Rien » = pas d'action)");
}
ok(enregistre && enregistre.chauffages.some((c) => c.nom === "Clim bureau"), "configuration envoyée avec le nouveau chauffage");
ok(enregistre.reglages.consigne_absence.winter === 15.5, "virgule décimale acceptée");
ok(enregistre.plannings.find((p) => p.id === "semaine_hiver").jours.includes(5), "samedi enregistré");
ok(racine.textContent.includes("Tout est enregistré à"), "indicateur après enregistrement");
// 0.17.0 : lien direct depuis la carte « automate »
w.history.pushState(null, "", "/chauffage-sur-mesure?onglet=chauffages&chauffage=climate.radiateur_bureau&rubrique=tempo");
w.dispatchEvent(new w.CustomEvent("location-changed"));
await new Promise((r) => setTimeout(r, 30));
ok(el2._onglet === "chauffages" && el2._sel.chauffage === "climate.radiateur_bureau", "lien direct : onglet et chauffage ouverts");
ok(root2.querySelector('[data-rubrique="tempo"].rubrique-visee'), "lien direct : rubrique Tempo mise en évidence");
ok(w.location.search === "", "lien direct : paramètres retirés de l'adresse");
// 0.19.0 : droits des utilisateurs (administrateur : rubrique dans l'onglet Général)
el2._onglet = "general"; el2._rendre();
await new Promise((r) => setTimeout(r, 30));
const droitIsa = root2.querySelector('[data-champ="droit-utilisateur"][data-cle="u_isa"]');
ok(root2.querySelector('[data-rubrique="droits"]') && droitIsa, "droits : rubrique et utilisateur non administrateur listés");
ok(!root2.querySelector('[data-cle="u_sys"]') && root2.querySelector('[data-rubrique="droits"]').textContent.includes("administrateur de Home Assistant"),
  "droits : administrateur fixe, utilisateur technique masqué");
droitIsa.value = "gestionnaire"; droitIsa.dispatchEvent(new w.Event("change", { bubbles: true }));
ok(el2._config.droits.utilisateurs.u_isa === "gestionnaire", "droits : profil choisi pour Camille");
el2.remove(); // arrête le rafraîchissement périodique

// Panneau ouvert par un Superviseur puis un Gestionnaire : onglets verrouillés selon le profil
for (const [profil, plannings] of [["superviseur", false], ["gestionnaire", true]]) {
  const hassP = { ...hass, callWS: async (msg) => {
    if (msg.type === "chauffage_sur_mesure/lire") {
      const r = await hass.callWS(msg);
      return { ...r, droits: { profil, nom: profil, carte: true, modes: true, couts: true, panneau: true, plannings, reglages: false } };
    }
    return hass.callWS(msg);
  } };
  const p = w.document.createElement("chauffage-sur-mesure-panneau");
  w.document.body.appendChild(p);
  p.hass = hassP;
  await new Promise((r) => setTimeout(r, 30));
  const rp = p.shadowRoot;
  ok(rp.querySelector(".bandeau-droits"), `${profil} : bandeau du profil`);
  p._onglet = "general"; p._rendre();
  ok(rp.querySelector('[data-champ="reglage"]').disabled && !rp.querySelector('[data-rubrique="droits"]'), `${profil} : Général en lecture seule, sans les droits`);
  p._onglet = "plannings"; p._rendre();
  const champ = rp.querySelector('[data-champ="plage-temperature"]');
  ok(champ && champ.disabled === !plannings, `${profil} : plannings ${plannings ? "modifiables" : "en lecture seule"}`);
  const avant = JSON.stringify(p._config);
  rp.querySelector('[data-action="nouveau-planning"]')?.click();
  ok((JSON.stringify(p._config) !== avant) === plannings, `${profil} : ajout de planning ${plannings ? "permis" : "refusé"}`);
  p.remove();
}
// 0.25.0 : panneau resté en cache → avis et bouton, jamais de rechargement d'office
{
  let rechargements = 0;
  w.chauffageSurMesureRecharger = () => { rechargements += 1; };
  const brouillon = el._original;
  el._original = JSON.stringify(el._config); // aucune modification en cours
  el.panel = { config: { version: "8.8.8" } };
  el.panel = { config: { version: "8.8.8" } };
  ok(rechargements === 0 && root.querySelector(".alerte [data-action='recharger-page']"), "panneau : avis avec bouton, pas de rechargement d'office");
  root.querySelector("[data-action='recharger-page']").click();
  ok(rechargements === 1, "panneau : rechargement seulement sur le bouton");
  el._original = "{}"; // simule une modification non enregistrée
  el.panel = { config: { version: "7.7.7" } };
  ok(root.querySelector("[data-action='recharger-page']").disabled, "panneau : bouton désactivé avec des modifications non enregistrées");
  el._original = brouillon;
  el.panel = { config: { version: null } };
}
// 0.21.0 : panneau en anglais (langue de l'utilisateur dans Home Assistant)
{
  w.fetch = async (url) => {
    const langue = String(url).match(/langues\/(\w+)\.json/)[1];
    return { ok: true, json: async () => JSON.parse(fs.readFileSync("./custom_components/chauffage_sur_mesure/frontend/langues/" + langue + ".json", "utf8")) };
  };
  const p = w.document.createElement("chauffage-sur-mesure-panneau");
  w.document.body.appendChild(p);
  p.hass = { ...hass, locale: { language: "en" } };
  await new Promise((r) => setTimeout(r, 60));
  let texte = p.shadowRoot.textContent;
  ok(texte.includes("Schedules") && texte.includes("Heaters") && texte.includes("About") && !texte.includes("Présence et modes"), "anglais : onglets traduits");
  p._onglet = "general"; p._rendre();
  texte = p.shadowRoot.textContent;
  ok(texte.includes("Outdoor temperature") && texte.includes("Sudden temperature drop"), "anglais : onglet Général traduit");
  p._onglet = "chauffages"; p._rendre();
  ok(p.shadowRoot.textContent.includes("Activation conditions"), "anglais : onglet Chauffages traduit");
  p.remove();
  // retour au français pour la suite éventuelle
  await (async () => { const q = w.document.createElement("chauffage-sur-mesure-panneau"); w.document.body.appendChild(q); q.hass = hass; await new Promise((r) => setTimeout(r, 30)); q.remove(); })();
}
if (erreurs.length) throw new Error(`ÉCHEC : ${erreurs.length} erreur(s) JavaScript dans le panneau`);
console.log("TOUT OK");
