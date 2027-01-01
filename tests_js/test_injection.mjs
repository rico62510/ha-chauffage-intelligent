/**
 * Test d'injection (0.25.1) : aucune valeur venant de l'utilisateur ou de Home Assistant ne doit
 * être interprétée comme du HTML.
 *
 * Toutes les chaînes de la configuration (noms, conditionnements, identifiants…), tous les
 * noms et attributs des entités Home Assistant et toutes les réponses du serveur reçoivent une
 * valeur piégée. Le panneau parcourt ensuite chaque onglet, chaque sous-vue et chaque élément
 * de liste ; la carte est affichée avec les mêmes valeurs. Aucun élément marqué data-xss ne
 * doit apparaître dans la page.
 *
 * Lancement depuis la racine du dossier : node tests_js/test_injection.mjs
 */
import { JSDOM, VirtualConsole } from "jsdom";
import fs from "fs";

const PIEGE = `"'><img data-xss src=x><b data-xss>`;
const erreurs = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => { if (!/Could not load img|Could not parse CSS/.test(e.message)) erreurs.push(e.message); });

// Chaînes piégées : on garde ce qui sert de clé technique (entités, dates, valeurs d'énumération)
// lisible par le code, et on piège tout ce qui est du texte libre ou un nom.
const CLES_TEXTE = /^(nom|name|libelle|titre|conditionnement|texte|description|message|raison|commentaire|piece_nom|groupe|etat|unite|friendly_name|unit_of_measurement|de|vers|signe)$/;
function pieger(valeur, cle = "") {
  if (Array.isArray(valeur)) return valeur.map((v) => pieger(v, cle));
  if (valeur && typeof valeur === "object") return Object.fromEntries(Object.entries(valeur).map(([k, v]) => [k, pieger(v, k)]));
  if (typeof valeur === "string" && CLES_TEXTE.test(cle)) return `${valeur}${PIEGE}`;
  return valeur;
}

const attendre = (ms = 15) => new Promise((r) => setTimeout(r, ms));
let echecs = 0;
const verifier = (racine, ou) => {
  const trouve = racine.querySelectorAll("[data-xss]");
  if (trouve.length) { echecs += 1; console.log(`ÉCHEC injection dans ${ou} : ${trouve[0].parentElement?.outerHTML.slice(0, 200)}`); }
};

// --- Panneau --------------------------------------------------------------------------------
{
  const dom = new JSDOM(`<!DOCTYPE html><body></body>`, { url: "http://localhost/chauffage-sur-mesure", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole: vc });
  const w = dom.window;
  w.confirm = () => false;
  w.prompt = () => null;
  w.structuredClone = (o) => JSON.parse(JSON.stringify(o));
  const conf = pieger(JSON.parse(fs.readFileSync("./tests_js/configuration_exemple.json")));
  // stock avec conditionnement piégé
  conf.stocks = [{ id: "pellets", nom: `Pellets${PIEGE}`, energie: "pellets", conditionnement: `sac${PIEGE}`, conditionnement_qte: 15, quantite_depart: 150, prix_unitaire: 0.4,
    date_depart: "2026-11-01", fin_saison: "2027-05-01", consommateurs: [], livraisons: [{ date: "2026-12-01", quantite: 150, prix: 60, note: PIEGE }], inventaires: [] }];
  const etats = {};
  for (const id of ["climate.poele_salon", "climate.radiateur_bureau", "switch.chauffe_eau", "sensor.saison", "person.eric", "binary_sensor.fenetre_salon", "sensor.reseau", "select.fil_pilote_salon", "sensor.temperature_exterieure"]) {
    etats[id] = { state: PIEGE, attributes: { friendly_name: `${id}${PIEGE}`, unit_of_measurement: PIEGE, current_temperature: PIEGE, temperature: PIEGE, target_temp_step: PIEGE, options: [PIEGE, "eco"], device_class: PIEGE } };
  }
  const analyse = pieger({
    debut: "2026-12-18T00:00:00+01:00", fin: "2026-12-25T00:00:00+01:00",
    etudiee: { heures: 168, chaleur_kwh: 410, achat_kwh: 470, combustibles_kwh: 455, eur_elec: 2.4, dju: 60, kwh_par_dju: 6.8, t_int: 19.2, t_ext: 9.4, jours: [{ j: "2026-12-18", chaleur_kwh: 55, dju: 8, t_ext: 10 }] },
    reference: { heures: 168, chaleur_kwh: 380, achat_kwh: 440, combustibles_kwh: 430, eur_elec: 2.1, dju: 52, kwh_par_dju: 7.3, t_int: 19, t_ext: 10.6 },
    decomposition: { possible: true, reference_kwh: 380, etudiee_kwh: 410, ecart_kwh: 30, effets: [{ cause: "climat", kwh: 24 }] },
    pourquoi: [{ cause: "climat", kwh: 24, signe: "+24", texte: "Plus froid" }],
    deperditions: { jours: 5, statut: "apprentissage", w_par_c: 320 },
    repartition: { total_kwh: 410, surface_m2: 168, kwh_m2: 2.4, kwh_m2_jour: 0.35, jours: 7, pieces: [{ id: "salon", nom: "Salon", kwh: 200, pct: 50, surface_m2: 40, kwh_m2: 5, kwh_m2_jour: 0.7 }], non_reparti_kwh: 0, non_reparti_pct: 0 },
    performance: { possible: true, dju: 27, dju_saison: 2300, dju_min: 10, coef_ep_elec: 1.9, coef_ep_elec_auto: true, coef_ep_combustible: 1, seuils: [70, 110, 180, 250, 330, 420], chaleur_kwh_m2: 97, finale_kwh_m2: 111, primaire_kwh_m2: 117, classe: "C" },
    evenements: [{ type: "fenetre", piece: "climate.poele_salon", piece_nom: "Salon", debut: "2026-12-22T14:05:00+01:00", fin: "2026-12-22T14:30:00+01:00", minutes: 25, kwh: 0.6, chauffages: ["climate.poele_salon"] },
      { type: "mode", debut: "2026-12-20T08:00:00+01:00", de: "present", vers: "absent" }],
  });
  const hass = {
    areas: { salon: { area_id: "salon", name: `Salon${PIEGE}` } }, devices: {}, entities: { "climate.poele_salon": { area_id: "salon" } },
    states: etats,
    user: { id: "u_admin", is_admin: true, name: `Eric${PIEGE}` },
    callWS: async (msg) => {
      switch (msg.type) {
        case "chauffage_sur_mesure/lire": return { configuration: conf, saison: PIEGE, modes: { effectif: PIEGE, demande: PIEGE },
          decisions: { "climate.poele_salon": { hvac_mode: PIEGE, consigne: PIEGE, raison: PIEGE } }, journal: [{ date: new Date().toISOString(), entite: PIEGE, texte: PIEGE }],
          forcages: { "climate.poele_salon": { jusqua: new Date(Date.now() + 3600e3).toISOString(), consigne: PIEGE } }, version: PIEGE };
        case "chauffage_sur_mesure/a_propos": return pieger({ version: "1", version_home_assistant: "2026.12", total: { fichiers: 1, lignes: 1, code: 1 }, langages: { Python: { fichiers: 1, lignes: 1, code: 1 } },
          installation: {}, entites: [{ entity_id: "sensor.x", nom: "X", domaine: "sensor", etat: "1", unite: "kWh", groupe: "G", commentaire: "C", desactivee: false }] });
        case "chauffage_sur_mesure/analyse": return analyse;
        case "chauffage_sur_mesure/analyse_evenement": return { debut: "2026-12-22T13:05:00+01:00", fin: "2026-12-22T16:30:00+01:00", piece: [], chauffages: {}, exterieur: [] };
        case "chauffage_sur_mesure/simuler": return pieger({ possible: true, ecart: -1, piece: "", heures: 10, heures_touchees: 10, deperdition_w_par_c: 300, source_deperdition: "periode", pct: -5,
          simule: { chaleur_kwh: -1, achat_elec_kwh: -1, eur_elec: -1, eur: -1, stocks: {} }, reel: { chaleur_kwh: 1, achat_elec_kwh: 1, eur_elec: 1, eur: 1, stocks: {} }, pieces: [{ id: "salon", nom: "Salon", chaleur_kwh: -1, eur: -1 }] });
        case "config/auth/list": return [{ id: "u_isa", name: `Camille${PIEGE}`, username: PIEGE, group_ids: ["system-users"], system_generated: false, is_active: true }];
        default: return { ok: true };
      }
    },
  };
  w.eval(fs.readFileSync("./custom_components/chauffage_sur_mesure/frontend/panneau.js", "utf8"));
  const el = w.document.createElement("chauffage-sur-mesure-panneau");
  w.document.body.appendChild(el);
  el.hass = hass;
  el.panel = { config: { version: PIEGE } };
  await attendre(50);
  const root = el.shadowRoot;
  verifier(root, "ouverture");
  if (!root.textContent.includes("<img data-xss")) { echecs += 1; console.log("ÉCHEC panneau : valeur piégée absente de l'affichage (test sans effet)"); }
  const onglets = [...root.querySelectorAll('[data-action="onglet"]')].map((b) => b.dataset.valeur);
  let vues = 0;
  // Navigation seulement (jamais d'action qui modifie la configuration)
  const NAVIGATION = ["energie-vue", "solaire-vue", "choisir-chauffage", "choisir-planning", "choisir-programme", "choisir-modele", "choisir-jour", "analyse-evenement", "simuler"];
  for (const onglet of onglets) {
    root.querySelector(`[data-action="onglet"][data-valeur="${onglet}"]`).click();
    await attendre(30);
    verifier(root, `onglet ${onglet}`);
    vues += 1;
    for (const action of NAVIGATION) {
      // les éléments sont recherchés à nouveau après chaque clic (la page est redessinée)
      const total = root.querySelectorAll(`[data-action="${action}"]`).length;
      for (let n = 0; n < Math.min(total, 8); n += 1) {
        const b = root.querySelectorAll(`[data-action="${action}"]`)[n];
        if (!b) break;
        b.click();
        await attendre(20);
        verifier(root, `onglet ${onglet} › ${action} n°${n}`);
        vues += 1;
        // revenir à l'onglet (certaines vues en changent)
        root.querySelector(`[data-action="onglet"][data-valeur="${onglet}"]`)?.click();
        await attendre(5);
      }
    }
  }
  // Listes déroulantes à recherche : ouvrir chacune (les options sont rendues à l'ouverture)
  for (const onglet of onglets) {
    root.querySelector(`[data-action="onglet"][data-valeur="${onglet}"]`).click();
    await attendre(20);
    for (const b of [...root.querySelectorAll(".liste-bouton")].slice(0, 40)) { b.click(); await attendre(5); verifier(root, `liste ${onglet}`); b.click(); }
  }
  console.log(`panneau : ${onglets.length} onglets, ${vues} vues parcourues`);
  if (onglets.length < 10 || vues < 20) { echecs += 1; console.log("ÉCHEC parcours trop court"); }
}

// --- Carte ----------------------------------------------------------------------------------
{
  const dom = new JSDOM(`<!DOCTYPE html><body></body>`, { url: "http://localhost/lovelace/0", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole: vc });
  const w = dom.window;
  w.customCards = [];
  const donnees = pieger({
    version: PIEGE, mode: { demande: "automatique", effectif: "present", libelle: "Présent" }, arret: false,
    tempo: { aujourdhui: PIEGE, demain: PIEGE, periode: PIEGE, libelle: "Tempo" },
    chauffages: [{ entite: "climate.poele_salon", nom: "Poêle", piece: "Salon", hvac_mode: PIEGE, consigne: PIEGE, temperature: PIEGE, raison: "R", libelle: "L", etat: "E" }],
    sections: [], journal: [{ date: new Date().toISOString(), texte: "T", entite: "climate.poele_salon" }],
  });
  const hass = {
    states: { "climate.poele_salon": { state: PIEGE, attributes: { friendly_name: `Poêle${PIEGE}`, current_temperature: PIEGE, temperature: PIEGE } } },
    callWS: async () => donnees, callService: async () => {}, language: "fr", locale: { language: "fr" },
    connection: { subscribeMessage: async () => () => {} },
  };
  w.eval(fs.readFileSync("./custom_components/chauffage_sur_mesure/frontend/carte.js", "utf8"));
  const carte = w.document.createElement("chauffage-sur-mesure-carte");
  carte.setConfig?.({ type: "custom:chauffage-sur-mesure-carte", titre: `Titre${PIEGE}` });
  w.document.body.appendChild(carte);
  carte.hass = hass;
  await attendre(80);
  verifier(carte.shadowRoot || carte, "carte");
  // la valeur piégée doit bien être affichée… comme du texte
  if (!(carte.shadowRoot || carte).textContent.includes("<img data-xss")) { echecs += 1; console.log("ÉCHEC carte : valeur piégée absente de l'affichage (test sans effet)"); }
  // éditeur visuel de la carte
  const editeur = w.customElements.get("chauffage-sur-mesure-carte")?.getConfigElement?.();
  if (editeur) {
    w.document.body.appendChild(editeur);
    editeur.setConfig?.({ titre: `Titre${PIEGE}` });
    editeur.hass = hass;
    await attendre(30);
    verifier(editeur.shadowRoot || editeur, "éditeur de carte");
  }
  console.log("carte : affichée");
}

if (erreurs.length) { console.log("Erreurs de script :", erreurs.slice(0, 5)); }
if (echecs) { console.log(`${echecs} ÉCHEC(S)`); process.exit(1); }
console.log("INJECTION OK");
process.exit(0); // les minuteries du panneau et de la carte garderaient le processus ouvert
