/**
 * Test de la carte v2 du tableau de bord dans un navigateur simulé (jsdom) :
 * vues Sections, Liste et Frise, entête configurable, sections renommées,
 * actions (mode, Arrêt), éditeur visuel.
 * Lancement depuis la racine du dossier : npm install jsdom puis node tests_js/test_carte.mjs
 */
import { JSDOM, VirtualConsole } from "jsdom";
import fs from "fs";
const virtualConsole = new VirtualConsole();
const erreurs = [];
virtualConsole.on("jsdomError", (e) => { erreurs.push(e); console.error(e.message); });
const dom = new JSDOM(`<!DOCTYPE html><body></body>`, { url: "http://localhost/lovelace", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole });
const w = dom.window;
w.confirm = () => true;
const appels = [];
const ws = [];
const minuit = new Date(); minuit.setHours(0, 0, 0, 0);
let donnees = {
  modes: { effectif: "present", demande: "automatique", present_force: false, invite_fin: null },
  tempo: { couleur: "rouge", heures_creuses: false },
  saison: "winter", temperature_exterieure: 4.5,
  personnes_presentes: ["Eric", "Camille"], personnes_suivies: 2,
  personnes: [{ nom: "Eric", present: true, distance_km: 0 }, { nom: "Camille", present: true, distance_km: 28.6 }], temperature_moyenne: 19.4,
  solaire: { surplus_w: 395 },
  chauffages: [
    { entity_id: "climate.poele_salon", nom: "Poêle <salon>", temperature: 20.5, consigne: 21, hvac_mode: "heat", hvac_action: "heating",
      raison: "Planning Semaine hiver", prochaine: { heure: new Date(Date.now() + 3600000).toISOString(), consigne: 17 }, modele: "Normal",
      plages: { aujourdhui: [[0, 19], [420, 21], [1380, 19]], demain: [[0, 19], [450, 21], [1380, 19]] } },
    { entity_id: "climate.radiateur_bureau", nom: "Bureau", temperature: 18, consigne: 7, hvac_mode: "heat", hvac_action: "idle",
      raison: "Coupé : Tempo rouge HP (hors-gel)", prochaine: null, modele: null, plages: { aujourdhui: null, demain: null } },
    { entity_id: "climate.poele_chambre", nom: "Poêle chambre", temperature: 19, consigne: 21, hvac_mode: "heat", hvac_action: "idle",
      raison: "Cycle de démarrage · 8 min", prochaine: null, modele: "Normal", demande_entite: "binary_sensor.demande_chambre", demande: false, plages: { aujourdhui: [[0, 19]], demain: [[0, 19]] } },
  ],
  gains_solaires: { solaire_kwh: 4.2, solaire_eur: 0.85 },
  vacances: { nom: "Marrakech", fin: "2027-05-31T12:00:00+02:00", fin_mode: "2027-05-31T06:00:00+02:00" },
  stocks: [{ id: "pellets", nom: "Pellets", unite: "kg", conditionnement: "sac", restant: 1942, restant_cond: 129.5, autonomie_jours: 157, alerte: false }],
  quotidien: [{ entity_id: "switch.cumulus", nom: "Cumulus", heures: 1.25, duree_h: 2.5, atteint: false, eau_chaude: false, rattrapage: true }],
};
const hass = {
  states: { "switch.cumulus": { state: "on" }, "climate.poele_salon": { state: "heat" } },
  callWS: async (msg) => {
    ws.push(msg.type);
    if (msg.type === "chauffage_sur_mesure/carte") return donnees;
    if (msg.type === "chauffage_sur_mesure/couts") {
      const n = msg.periode === "12m" ? 12 : msg.periode === "31j" ? 31 : 7;
      return { periode: msg.periode, postes: [["chauffage", "Électricité chauffage"], ["pellets", "Pellets"], ["hc", "Chauffe-eau en heures creuses"], ["solaire", "Gain solaire"]],
        barres: Array.from({ length: n }, (_, i) => ({ cle: msg.periode === "12m" ? `2026-${String(i + 1).padStart(2, "0")}` : `2026-12-${String(i + 1).padStart(2, "0")}`,
          chauffage: 1.2, pellets: 4, hc: 0.4, solaire: 0.8, kwh: { chauffage: 6, hc: 2.5, solaire: 4 } })),
        total: 33.6, total_precedent: 40, gain_solaire: 5.6 };
    }
    if (msg.type === "history/history_during_period") {
      const t = (h) => (minuit.getTime() + h * 3600000) / 1000;
      return {
        "climate.poele_salon": [{ s: "heat", a: { hvac_action: "idle" }, lu: t(0) }, { s: "heat", a: { hvac_action: "heating" }, lu: t(7) }, { s: "heat", a: { hvac_action: "idle" }, lu: t(9) }],
        "climate.poele_chambre": [{ s: "heat", a: { hvac_action: "idle" }, lu: t(0) }, { s: "heat", a: { hvac_action: "heating" }, lu: t(7) }, { s: "heat", a: { hvac_action: "idle" }, lu: t(9) }],
        "binary_sensor.demande_chambre": [{ s: "off", lu: t(0) }, { s: "on", lu: t(8) }, { s: "off", lu: t(12) }],
        "switch.cumulus": [{ s: "off", lu: t(0) }, { s: "on", lu: t(1) }, { s: "off", lu: t(2) }],
      };
    }
    throw new Error("inconnu " + msg.type);
  },
  callService: async (d, s, data) => { appels.push([d, s, data]); },
};
const code = fs.readFileSync("./custom_components/chauffage_sur_mesure/frontend/carte.js", "utf8");
w.eval(code);
w.eval(code); // double chargement toléré
const attendre = (ms = 30) => new Promise((r) => setTimeout(r, ms));
const verifier = (cond, msg) => { if (!cond) { console.error("ÉCHEC :", msg); process.exit(1); } console.log("ok", msg); };

// --- Vue Sections, sans configuration de sections
const carte = w.document.createElement("chauffage-sur-mesure-carte");
carte.setConfig({ titre: "Maison" });
w.document.body.appendChild(carte);
carte.hass = hass;
await attendre();
let t = carte.shadowRoot.textContent;
verifier(t.includes("Maison") && t.includes("Chauffe"), "titre et état");
verifier(t.includes("1 chauffage sur 3 chauffe"), "résumé x sur y");
verifier(t.includes("Tempo Rouge · HP") && t.includes("Hiver") && t.includes("ext. 4,5°"), "pastilles et température extérieure");
verifier(t.includes("Solaire +395 W") && /Cumulus 1,[23]\d? h \/ 2,5 h/.test(t), "solaire et cumulus dans l'entête");
verifier(/Pellets 1(29|30) sacs · 157 j/.test(t), "stock de pellets dans l'entête");
verifier(t.includes("Solaire aujourd'hui 4,2 kWh · 0,85 €"), "gain solaire du jour dans l'entête");
verifier(t.includes("Eric à la maison · Camille à 28,6 km"), "présence : à la maison ou distance dans le rayon");
verifier(t.includes("Vacances « Marrakech » · retour le 31 mai"), "vacances dans l'entête");
verifier(t.includes("Poêle <salon>") && !carte.shadowRoot.innerHTML.includes("<salon>"), "nom échappé");
verifier(carte.shadowRoot.querySelectorAll(".tuile").length === 4, "une tuile par chauffage et pour le cumulus");
verifier(carte.shadowRoot.querySelector(".tuile .flamme"), "flamme animée sur le chauffage qui chauffe");
verifier(t.includes("Cycle du poêle") && t.includes("hors-gel") && t.includes("Rattrapage en heures creuses"), "états cycle, hors-gel, rattrapage");

// --- Sections configurées, noms personnalisés, section « Autres »
carte.setConfig({ titre: "Maison", sections: [
  { titre: "Rez-de-chaussée", chauffages: [{ entity: "climate.poele_salon", nom: "Salon" }, "climate.radiateur_bureau"] },
  { titre: "Eau chaude", replie: true, chauffages: ["switch.cumulus"] },
] });
await attendre();
t = carte.shadowRoot.textContent;
verifier(t.includes("Rez-de-chaussée") && t.includes("Salon") && !t.includes("Poêle <salon>"), "section et nom personnalisé");
verifier(t.includes("19,3°") || t.includes("19,2°"), "moyenne de la section");
verifier(t.includes("Autres") && t.includes("Poêle chambre"), "section Autres pour les non placés");
verifier(!carte.shadowRoot.querySelector('[data-entite="switch.cumulus"]'), "section repliée");
carte.shadowRoot.querySelector('[data-section="s1"]').click();
await attendre();
verifier(carte.shadowRoot.querySelector('[data-entite="switch.cumulus"]'), "section dépliée au clic");

// --- Actions
carte.shadowRoot.querySelector('[data-mode="present_force"]').click();
await attendre();
verifier(JSON.stringify(appels.at(-1)) === JSON.stringify(["chauffage_sur_mesure", "definir_mode", { mode: "present_force" }]), "changement de mode");
carte.shadowRoot.getElementById("arret").click();
await attendre();
verifier(appels.at(-1)[2]?.mode === "arret", "bouton Arrêt");
donnees = { ...donnees, modes: { effectif: "arret", demande: "arret" } };
await carte._lire();
carte.shadowRoot.getElementById("arret").click();
await attendre();
verifier(appels.at(-1)[1] === "quitter_arret", "sortie d'Arrêt");

// --- Entête : éléments choisis, style sans entête
carte.setConfig({ entete: { style: "sobre", elements: ["moyenne"] } });
await attendre();
t = carte.shadowRoot.textContent;
verifier(!t.includes("Tempo") && !carte.shadowRoot.querySelector("[data-mode]") && t.includes("moyenne"), "éléments de l'entête configurables");
carte.setConfig({ entete: { style: "aucun" } });
await attendre();
verifier(!carte.shadowRoot.querySelector(".entete"), "carte sans entête");

// --- Vue Liste
carte.setConfig({ vue: "liste" });
await attendre();
verifier(carte.shadowRoot.querySelectorAll(".ligne-liste").length === 4, "vue liste");

// --- Vue Frise
carte.setConfig({ vue: "frise" });
await attendre(80);
verifier(ws.includes("history/history_during_period"), "historique lu pour la frise");
verifier(carte.shadowRoot.querySelectorAll(".frise-ligne").length === 5, "une ligne par chauffage + graduations");
const salon = carte.shadowRoot.querySelector('.frise-ligne[data-entite="climate.poele_salon"]');
verifier(salon.querySelectorAll(".plage").length >= 3 && salon.querySelector(".chauffe"), "consignes prévues et chauffe réelle");
verifier(salon.textContent.includes("2 h 00"), "total de chauffe du jour");
verifier(carte.shadowRoot.querySelector('.frise-ligne[data-entite="climate.poele_chambre"]').textContent.includes("1 h 00"),
  "zone de poêle : chauffe = poêle en chauffe ∩ demande de la zone (0.18.7)");
verifier(carte.shadowRoot.querySelector('.frise-ligne[data-entite="switch.cumulus"]').textContent.includes("1 h 00"), "chauffe du cumulus");
verifier(carte.shadowRoot.querySelector('.frise-ligne[data-entite="climate.radiateur_bureau"] .horsgel'), "hors-gel hachuré");
carte.shadowRoot.querySelector('[data-periode="demain"]').click();
await attendre();
verifier(!carte.shadowRoot.querySelector(".maintenant") && !carte.shadowRoot.querySelector(".chauffe"), "demain : prévu seulement");

// --- Vue Coûts (0.11.0)
carte.setConfig({ vue: "couts" });
await attendre(60);
t = carte.shadowRoot.textContent;
verifier(carte.shadowRoot.querySelectorAll(".histogramme g").length === 7, "histogramme : 7 barres");
verifier(t.includes("33,60 €") && t.includes("-6,40 €") && t.includes("Économie solaire et batterie (sous l'axe)") && t.includes("coût réel"), "totaux, écart et légende");
verifier(carte.shadowRoot.querySelectorAll(".histogramme g")[0].querySelectorAll("rect").length === 4, "barre empilée : 3 postes + gain solaire");
// 0.12.3 : total au-dessus de la barre, gain solaire en dessous
const montants = [...carte.shadowRoot.querySelectorAll(".histogramme g")[0].querySelectorAll("text.montant")].map((t) => t.textContent);
verifier(/^5,60\s€$/.test(montants[0]) && /^−0,80\s€$/.test(montants[1]), "montants : total 5,60 € et gain −0,80 €");
carte.shadowRoot.querySelector('[data-periode-couts="12m"]').click();
await attendre(60);
verifier(carte.shadowRoot.querySelectorAll(".histogramme g").length === 12, "12 mois");
verifier(carte.shadowRoot.querySelectorAll(".histogramme text.montant:not(.gain)").length === 12, "12 mois : un total par barre");

// --- Éditeur visuel
const editeur = w.customElements.get("chauffage-sur-mesure-carte").getConfigElement();
w.document.body.appendChild(editeur);
let publie = null;
editeur.addEventListener("config-changed", (e) => { publie = e.detail.config; });
editeur.setConfig({ type: "custom:chauffage-sur-mesure-carte", titre: "Maison" });
editeur.hass = hass;
await attendre();
editeur.shadowRoot.querySelector('[data-action="ajouter-section"]').click();
await attendre();
verifier(publie?.sections?.length === 1, "éditeur : ajout d'une section");
const ajout = editeur.shadowRoot.querySelector("[data-ajout]");
ajout.value = "climate.poele_salon";
ajout.dispatchEvent(new w.Event("change"));
await attendre();
verifier(publie.sections[0].chauffages[0] === "climate.poele_salon", "éditeur : chauffage ajouté à la section");
const nom = editeur.shadowRoot.querySelector("[data-chauffage]");
nom.value = "Salon";
nom.dispatchEvent(new w.Event("change"));
await attendre();
verifier(publie.sections[0].chauffages[0].nom === "Salon", "éditeur : renommage");
const vue = editeur.shadowRoot.querySelector('[data-cle-config="vue"]');
vue.value = "frise";
vue.dispatchEvent(new w.Event("change"));
await attendre();
verifier(publie.vue === "frise" && editeur.shadowRoot.querySelector('[data-cle-config="frise.periode"]'), "éditeur : choix de la vue");
const tempo = editeur.shadowRoot.querySelector('[data-element="tempo"]');
tempo.checked = false;
tempo.dispatchEvent(new w.Event("change"));
await attendre();
verifier(!publie.entete.elements.includes("tempo"), "éditeur : éléments de l'entête");

// --- 0.17.0 : vue automate (armoire à relais), contacts = liens vers le panneau
donnees = { ...donnees, modes: { effectif: "present", demande: "automatique" },
  chauffages: donnees.chauffages.map((c, i) => ({ ...c, etape: ["consigne", "tempo", "manuel"][i], modele_id: "normal", planning_id: "semaine" })),
  chauffages_hors_service: [{ entity_id: "climate.garage", nom: "Garage", raison: "Hors service (arrêt forcé)", etape: "service", hvac_mode: "off", consigne: null }] };
hass.user = { is_admin: true };
const adresses = [];
w.history.pushState = (_e, _t, url) => adresses.push(url);
carte.setConfig({ titre: "Maison", vue: "automate" });
carte.hass = { ...hass };
await carte._lire();
await attendre(60);
const auto = carte.shadowRoot.querySelector(".automate");
verifier(auto && carte.shadowRoot.querySelectorAll("svg.armoire").length === 3, "automate : armoire, hors service et machine à billes");
verifier(auto.textContent.includes("Garage") && auto.textContent.includes("Hors service"), "automate : chauffage hors service affiché");
const tempoBureau = [...carte.shadowRoot.querySelectorAll("[data-lien]")].find((g) => g.dataset.lien.includes("radiateur_bureau") && g.dataset.lien.includes("tempo"));
verifier(tempoBureau && tempoBureau.textContent.includes("ouvert"), "automate : contact Tempo ouvert sur le bureau");
tempoBureau.dispatchEvent(new w.Event("click"));
verifier(adresses.at(-1) === "/chauffage-sur-mesure?onglet=chauffages&chauffage=climate.radiateur_bureau&rubrique=tempo", "automate : lien vers la configuration Tempo du chauffage");
carte.shadowRoot.querySelector('[data-selection="climate.radiateur_bureau"]').dispatchEvent(new w.Event("click"));
await attendre();
verifier(carte.shadowRoot.getElementById("bille").dataset.arret === "326", "automate : la bille s'arrête au contact Tempo");

// --- 0.17.1 : chauffages masqués sur la carte
carte.setConfig({ titre: "Maison", vue: "automate", exclus: ["climate.radiateur_bureau", "climate.garage"] });
await attendre(30);
verifier(!carte.shadowRoot.querySelector('[data-selection="climate.radiateur_bureau"]') && !carte.shadowRoot.textContent.includes("Garage"), "chauffages masqués (automate)");
carte.setConfig({ titre: "Maison", exclus: ["climate.radiateur_bureau"] });
await attendre(30);
verifier(!carte.shadowRoot.querySelector('[data-entite="climate.radiateur_bureau"]') && carte.shadowRoot.querySelector('[data-entite="climate.poele_salon"]'), "chauffage masqué (tuiles)");
const exclu = editeur.shadowRoot.querySelector('[data-exclu="climate.poele_chambre"]');
exclu.checked = true;
exclu.dispatchEvent(new w.Event("change"));
await attendre();
verifier(publie.exclus.includes("climate.poele_chambre"), "éditeur : chauffage masqué");

// 0.19.0 : profil « Lecture » — ni modes, ni coûts, ni liens vers le panneau
donnees.droits = { profil: "lecture", nom: "Lecture", carte: true, modes: false, couts: false, panneau: false, plannings: false, reglages: false };
delete donnees.gains_solaires.solaire_eur;
carte.setConfig({ vue: "automate" });
await carte._lire();
await attendre();
verifier(!carte.shadowRoot.querySelector("[data-mode]") && !carte.shadowRoot.getElementById("arret"), "lecture : pas de boutons de mode");
verifier(!carte.shadowRoot.querySelector("[data-lien]"), "lecture : pas de liens vers le panneau");
verifier(!carte.shadowRoot.textContent.includes(" €"), "lecture : pas de montant dans l'en-tête");
const appelsCouts = ws.filter((t) => t.endsWith("/couts")).length;
carte.setConfig({ vue: "couts" });
await attendre();
verifier(carte.shadowRoot.textContent.includes("ne permet pas de voir les coûts") && ws.filter((t) => t.endsWith("/couts")).length === appelsCouts,
  "lecture : vue Coûts refusée sans appel au serveur");
delete donnees.droits;

// 0.20.0 : Tempo indisponible → avertissement clair dans l'en-tête, couleur en mémoire signalée
carte.setConfig({ titre: "Maison" });
donnees.tempo = { couleur: null, heures_creuses: false, etat: "panne",
  alerte: "Tempo indisponible : le service Tempo en ligne ne répond pas. Les chauffages suivent leur réglage « si Tempo est indisponible » ; ce n'est pas une panne de l'intégration." };
await carte._lire();
await attendre();
const alerte = carte.shadowRoot.querySelector(".alerte-tempo");
verifier(alerte && alerte.classList.contains("panne") && alerte.textContent.includes("pas une panne de l'intégration"), "Tempo : avertissement de panne");
donnees.tempo = { couleur: "rouge", heures_creuses: false, couleur_demain: "bleu", etat: "degrade", alerte: "Tempo : le service ne répond pas. La couleur du jour, gardée en mémoire, reste utilisée." };
await carte._lire();
await attendre();
verifier(carte.shadowRoot.querySelector(".alerte-tempo:not(.panne)") && carte.shadowRoot.querySelector('.pastille.alerte[title="Demain : Bleu"]'), "Tempo : couleur en mémoire et lendemain");
donnees.tempo = { couleur: "rouge", heures_creuses: false, etat: "ok", alerte: "" };
await carte._lire();
await attendre();
verifier(!carte.shadowRoot.querySelector(".alerte-tempo"), "Tempo : pas d'avertissement quand tout va bien");

// 0.25.0 : nouvelle version installée → avis et bouton, jamais de rechargement d'office
let rechargements = 0;
w.chauffageSurMesureRecharger = () => { rechargements += 1; };
donnees.version = "9.9.9";
await carte._lire();
await carte._lire();
await attendre();
verifier(rechargements === 0 && carte.shadowRoot.querySelector(".avis-version")?.textContent.includes("9.9.9"), "version installée différente : avis, pas de rechargement d'office");
carte.shadowRoot.getElementById("recharger").click();
verifier(rechargements === 1, "version installée différente : rechargement seulement sur le bouton");
delete donnees.version;
await carte._lire();
await attendre();
verifier(!carte.shadowRoot.querySelector(".avis-version"), "même version : pas d'avis");

// 0.21.0 : multilingue — la carte suit la langue de l'utilisateur dans Home Assistant
w.fetch = async (url) => {
  const langue = String(url).match(/langues\/(\w+)\.json/)[1];
  return { ok: true, json: async () => JSON.parse(fs.readFileSync("./custom_components/chauffage_sur_mesure/frontend/langues/" + langue + ".json", "utf8")) };
};
carte.setConfig({ titre: "" });
carte._hass = { ...hass, locale: { language: "en" } };
await carte._lire();
await attendre();
t = carte.shadowRoot.textContent;
verifier(t.includes("Automatic") && t.includes("Forced home") && t.includes("Tempo Red") && !t.includes("Automatique"), "anglais : en-tête traduit");
carte._hass = { ...hass, locale: { language: "de-DE" } };
await carte._lire();
await attendre();
t = carte.shadowRoot.textContent;
verifier(t.includes("Automatisch") && t.includes("Winter"), "allemand : en-tête traduit");
carte._hass = { ...hass, locale: { language: "pt" } }; // langue non proposée → anglais
await carte._lire();
await attendre();
verifier(carte.shadowRoot.textContent.includes("Automatic"), "langue non proposée : anglais");
carte._hass = hass;
await carte._lire();
await attendre();
verifier(carte.shadowRoot.textContent.includes("Automatique"), "retour au français");

carte.remove();
editeur.remove();
verifier(erreurs.length === 0, "aucune erreur JavaScript");
console.log("CARTE OK");
process.exit(0);
