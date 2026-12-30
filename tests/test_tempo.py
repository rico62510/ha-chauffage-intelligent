"""Source Tempo intégrée (0.20.0) : jour Tempo, heures creuses, cache, relectures, secours."""
from datetime import datetime, timedelta

from logique.conditions import condition_tempo
from logique.modeles import Chauffage, Configuration
from logique.tempo import (
    ETAT_DEGRADE, ETAT_OK, ETAT_PANNE, SOURCE_API, CacheTempo, ReglagesTempo, heures_creuses,
    jour_tempo, message_alerte,
)

R = ReglagesTempo(source=SOURCE_API)


def t(jour: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 12, jour, h, m)


def test_jour_tempo_et_heures_creuses():
    assert jour_tempo(R, t(31, 5, 59)).isoformat() == "2026-12-30"  # avant 6 h : la veille
    assert jour_tempo(R, t(31, 6, 0)).isoformat() == "2026-12-31"
    assert heures_creuses(R, t(30, 22, 0)) and heures_creuses(R, t(31, 5, 59))
    assert not heures_creuses(R, t(31, 6, 0)) and not heures_creuses(R, t(30, 21, 59))


def test_reponses_du_service_et_couleur_du_moment():
    cache = CacheTempo()
    assert cache.integrer_jour({"dateJour": "2026-12-30", "codeJour": 3, "libCouleur": "Rouge"}) == "rouge"
    assert cache.integrer_jour({"dateJour": "2026-12-31", "codeJour": 0}) is None  # pas encore connue
    assert cache.integrer_jour({"dateJour": "n'importe quoi", "codeJour": 1}) is None
    assert cache.couleur(R, t(30, 12)) == "rouge" and cache.couleur(R, t(31, 3)) == "rouge"
    assert cache.couleur(R, t(31, 7)) is None and cache.couleur_demain(R, t(30, 12)) is None
    cache.integrer_tarifs({"bleuHC": 0.1356, "rougeHP": 0.7295, "blancHP": 0})
    assert cache.prix("rouge", False) == 0.7295 and cache.prix("bleu", True) == 0.1356
    assert cache.prix("blanc", False) is None  # tarif nul ignoré
    cache.integrer_stats({"joursRougesRestants": 16, "joursBleusRestants": 204})
    assert cache.restants == {"rouge": 16, "bleu": 204}


def test_quand_relire():
    cache = CacheTempo()
    assert cache.a_relire(R, t(30, 8))  # rien en cache
    cache.integrer_jour({"dateJour": "2026-12-30", "codeJour": 1})
    cache.noter_reussite(t(30, 8), extras=True)
    assert not cache.a_relire(R, t(30, 8, 30))  # couleur connue, avant 11 h, intervalle 60 min
    assert cache.a_relire(R, t(30, 11, 0))  # couleur du lendemain attendue
    cache.integrer_jour({"dateJour": "2026-12-31", "codeJour": 2})
    cache.noter_reussite(t(30, 11, 0))
    assert not cache.a_relire(R, t(30, 11, 30)) and cache.a_relire(R, t(30, 12, 0))
    # échec : nouvel essai seulement après 15 min
    cache.noter_echec(t(30, 12, 0), "délai dépassé")
    assert not cache.a_relire(R, t(30, 12, 10)) and cache.a_relire(R, t(30, 12, 15))


def test_panne_le_cache_garde_la_couleur_puis_secours():
    cache = CacheTempo()
    cache.integrer_jour({"dateJour": "2026-12-30", "codeJour": 3})
    cache.integrer_jour({"dateJour": "2026-12-31", "codeJour": 1})
    cache.noter_reussite(t(30, 11))
    assert cache.etat(R, t(30, 12)) == ETAT_OK
    cache.noter_echec(t(30, 13), "Internet coupé")
    assert cache.etat(R, t(31, 4)) == ETAT_DEGRADE  # la couleur du jour en cours reste connue
    assert cache.etat(R, t(31, 20)) == ETAT_DEGRADE  # et celle du lendemain, lue la veille
    assert cache.etat(R, t(32 - 1, 23)) == ETAT_DEGRADE
    assert cache.etat(R, datetime(2027, 1, 1, 7)) == ETAT_PANNE
    assert cache.echec_depuis == t(30, 13)
    texte = message_alerte(SOURCE_API, ETAT_PANNE, cache)
    assert "ne répond pas" in texte and "Internet coupé" in texte and "pas une panne de l'intégration" in texte
    assert message_alerte(SOURCE_API, ETAT_OK, cache) == ""
    # stockage
    relu = CacheTempo.depuis_dict(cache.vers_dict())
    assert relu.jours == cache.jours and relu.erreur == "Internet coupé" and relu.echec_depuis == cache.echec_depuis


def test_chauffage_de_secours():
    radiateur = Chauffage.depuis_dict({"entity_id": "climate.r", "tempo_actif": True})
    poele = Chauffage.depuis_dict({"entity_id": "climate.p", "tempo_actif": True, "tempo_secours": True})
    radiateur.tempo_secours = False
    assert condition_tempo(radiateur, None, None, False, True) == (False, "Tempo indisponible (secours : pas de chauffe)")
    assert condition_tempo(poele, None, None, False, False) == (True, "")
    radiateur.tempo_secours = None  # réglage général
    assert condition_tempo(radiateur, None, None, False, True)[0] is True
    assert Chauffage.depuis_dict(poele.vers_dict()).tempo_secours is True


def test_reglages_tempo_dans_la_configuration():
    config = Configuration.depuis_dict({"reglages": {"tempo": {"source": "api", "hc_debut": "21:30", "reessai_min": 0}}})
    assert config.reglages.tempo.source == "api" and config.reglages.tempo.hc_debut == "21:30"
    assert config.reglages.tempo.reessai_min == 1  # borné
    assert Configuration.depuis_dict({}).reglages.tempo.source == "capteurs"  # anciennes configurations
    assert Configuration.depuis_dict({"reglages": {"tempo": {"source": "pirate", "hc_fin": "99:99"}}}).reglages.tempo.hc_fin == "06:00"
    relu = Configuration.depuis_dict(config.vers_dict())
    assert relu.reglages.tempo == config.reglages.tempo
    assert timedelta(minutes=relu.reglages.tempo.intervalle_min) == timedelta(hours=1)


def test_offres_et_debut_du_jour():
    from logique.tempo import appliquer_offre
    octopus = appliquer_offre(ReglagesTempo(source=SOURCE_API), "octopus_octotempo")
    assert (octopus.hc_debut, octopus.hc_fin, octopus.debut_jour, octopus.prix_auto) == ("21:00", "07:00", "06:00", False)
    # 6 h 30 : couleur du nouveau jour, mais encore en heures creuses (jusqu'à 7 h)
    assert jour_tempo(octopus, t(31, 6, 30)).isoformat() == "2026-12-31"
    assert heures_creuses(octopus, t(31, 6, 30)) and heures_creuses(octopus, t(30, 21, 0))
    assert not heures_creuses(octopus, t(31, 7, 0))
    # Offre libre : rien ne change ; offre inconnue en stockage → libre
    assert appliquer_offre(octopus, "perso").hc_debut == "21:00"
    assert ReglagesTempo.depuis_dict({"offre": "inconnue"}).offre == "perso"
    assert ReglagesTempo.depuis_dict({}).debut_jour == "06:00"
