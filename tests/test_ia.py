"""Tests des fonctions pures des flows IA (découpage, diagnostic) et du script d'observabilité."""

from afficher_observabilite import resumer_cibles, resumer_logs
from ia.diagnostic import construire_question, extraire_erreurs
from ia.indexer_documentation import decouper_en_chunks, titre_du_markdown
from ia.ollama import nettoyer_reflexion, nombre_threads
from ia.repondre import construire_prompt


def test_decouper_regroupe_les_paragraphes_jusqu_a_la_taille():
    texte = "\n\n".join(["a" * 300, "b" * 300, "c" * 300])
    chunks = decouper_en_chunks(texte, taille=700, chevauchement=0)
    assert chunks == ["a" * 300 + "\n\n" + "b" * 300, "c" * 300]


def test_decouper_reprend_le_dernier_paragraphe_en_chevauchement():
    texte = "\n\n".join(["a" * 300, "b" * 50, "c" * 300])
    chunks = decouper_en_chunks(texte, taille=400, chevauchement=100)
    assert chunks[0] == "a" * 300 + "\n\n" + "b" * 50
    assert chunks[1].startswith("b" * 50 + "\n\n" + "c" * 300)


def test_decouper_tronconne_un_paragraphe_trop_long():
    chunks = decouper_en_chunks("x" * 1000, taille=400, chevauchement=0)
    assert [len(c) for c in chunks] == [400, 400, 200]


def test_decouper_ignore_le_vide():
    assert decouper_en_chunks("\n\n   \n\n") == []


def test_titre_du_markdown_prend_le_premier_h1_ou_le_repli():
    assert titre_du_markdown("intro\n\n# Mon titre\n## Sous-titre", "repli") == "Mon titre"
    assert titre_du_markdown("## seulement h2", "repli") == "repli"


def test_extraire_erreurs_filtre_par_niveau_et_mot_cle_sans_doublons():
    logs = [
        {"level": 20, "message": "Démarrage"},
        {"level": 20, "message": "dbt : 1 test en échec"},
        {"level": 40, "message": "RuntimeError: dbt build"},
        {"level": 40, "message": "RuntimeError: dbt build"},
        {"level": 20, "message": "Fin"},
    ]
    assert extraire_erreurs(logs) == ["dbt : 1 test en échec", "RuntimeError: dbt build"]


def test_extraire_erreurs_garde_les_dernieres_lignes():
    logs = [{"level": 40, "message": f"erreur {i}"} for i in range(30)]
    resultat = extraire_erreurs(logs, maximum=3)
    assert resultat == ["erreur 27", "erreur 28", "erreur 29"]


def test_construire_question_mentionne_flow_et_erreurs():
    question = construire_question("transformation-dbt", ["test valeur_positive en échec"])
    assert "transformation-dbt" in question
    assert "- test valeur_positive en échec" in question
    question_vide = construire_question("x", [])
    assert "aucun message" in question_vide


def test_construire_prompt_cite_les_sources():
    extraits = [{"source": "docs/adr/0008.md", "titre": "SSO", "contenu": "Keycloak…"}]
    prompt = construire_prompt("Comment ?", extraits)
    assert "[docs/adr/0008.md] (SSO)" in prompt
    assert prompt.endswith("Question : Comment ?")


def test_resumer_cibles_trie_et_signale_prometheus_injoignable():
    reponse = {
        "data": {
            "activeTargets": [
                {"labels": {"job": "traefik"}, "health": "up", "lastError": ""},
                {"labels": {"job": "alloy"}, "health": "down", "lastError": "refus"},
            ]
        }
    }
    assert resumer_cibles(reponse) == [("alloy", "down", "refus"), ("traefik", "up", "")]
    assert resumer_cibles({"erreur": "timeout"})[0][1] == "injoignable"


def test_resumer_logs_trie_par_volume_decroissant():
    reponse = {
        "data": {
            "result": [
                {"metric": {"service": "traefik"}, "value": [0, "12"]},
                {"metric": {"service": "prefect-worker"}, "value": [0, "40"]},
            ]
        }
    }
    assert resumer_logs(reponse) == [("prefect-worker", 40), ("traefik", 12)]
    assert resumer_logs({"erreur": "x"}) == []


def test_nettoyer_reflexion_retire_le_bloc_think_multiligne():
    assert nettoyer_reflexion("<think>\nje réfléchis\n</think>\n\nParis.") == "Paris."
    assert nettoyer_reflexion("Paris.") == "Paris."


def test_nombre_threads_lit_la_variable_et_refuse_une_valeur_invalide(monkeypatch):
    monkeypatch.setenv("OLLAMA_THREADS", "2.0")
    assert nombre_threads() == 2
    monkeypatch.setenv("OLLAMA_THREADS", "beaucoup")
    try:
        nombre_threads()
    except ValueError as erreur:
        assert "OLLAMA_THREADS" in str(erreur)
    else:
        raise AssertionError("une valeur non numérique doit lever ValueError")
