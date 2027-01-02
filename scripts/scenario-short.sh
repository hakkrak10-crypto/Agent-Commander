#!/bin/sh
# Scenario de demonstration : un short pilote de bout en bout par AI Commander.
#
# Ce que fait ce script :
#   1. il cree le projet, ses objectifs, ses contraintes et son budget ;
#   2. il cree les trois taches du short dans l'ordre, avec leurs dependances
#      et leurs criteres d'acceptation (le format reel du short, pas des
#      criteres inventes) ;
#   3. il declare le producteur et demande les autorisations ; en mode simule
#      il les approuve lui-meme (aucun appel facture), avec un vrai modele il
#      s'arrete et te donne les commandes exactes ;
#   4. pour chaque tache dont les prerequis sont valides, il lance la chaine :
#      brief, envoi, livrable, controle, refus motive, correction, nouveau
#      controle ;
#   5. il s'arrete AVANT la validation : c'est ta decision, et elle se prend
#      depuis le telephone (application ou page mobile).
#
# Rejouable : relance la meme commande. Il reprend ou la chaine s'est arretee
# et ne cree ni projet, ni tache, ni producteur, ni mission en double.
#
# Sans cle : tout tourne avec le producteur simule, qui omet volontairement un
# element a sa premiere tentative pour que le controle ait quelque chose a
# refuser. Avec une cle dans .env et --llm, ce sont les memes commandes qui
# appellent un vrai modele ; il faut alors approuver toi-meme les autorisations
# (voir docs/SCENARIO-SHORT.md).
#
# Usage :
#   ./scripts/scenario-short.sh            # producteur simule, sans cle, sans cout
#   ./scripts/scenario-short.sh --llm      # vrai modele (cle dans .env)
#   ./scripts/scenario-short.sh --aide     # ce mode d'emploi
#
# Variables reconnues : COMMANDER (commande a utiliser), PYTHON (interprete
# pour lire la base en lecture seule), AI_COMMANDER_DB (celle du .env sinon).
set -eu

# ---- options ---------------------------------------------------------------
NOM_PRODUCTEUR=producteur-simule
TYPE_PRODUCTEUR=simulated
COUT_PRODUCTEUR=0.0
AIDE=0
for argument in "$@"; do
    case "$argument" in
        --aide|-h|--help) AIDE=1 ;;
        --llm)
            # Cout estime par appel : une estimation declaree pour la borne de
            # budget, pas un tarif. Le cout reel vient des tokens rapportes.
            NOM_PRODUCTEUR=producteur-llm; TYPE_PRODUCTEUR=llm; COUT_PRODUCTEUR=0.5
            ;;
        *)
            printf 'Option inconnue : %s\n' "$argument" >&2
            printf 'Utilise --aide pour le mode d emploi.\n' >&2
            exit 2
            ;;
    esac
done

if [ "$AIDE" = 1 ]; then
    cat <<'AIDE'
Scenario de demonstration : un short pilote de bout en bout par AI Commander.

  ./scripts/scenario-short.sh             producteur simule : aucun cout, aucune cle
  ./scripts/scenario-short.sh --llm       vrai modele : cle ANTHROPIC_API_KEY ou
                                          GEMINI_API_KEY dans .env, et les prix
                                          renseignes (sinon le CORE demande
                                          l'approbation « cout inconnu »)
  ./scripts/scenario-short.sh --aide      ce texte

Le script cree un projet, trois taches avec leurs dependances et leurs
criteres, puis lance la chaine jusqu'au controle. Il s'arrete avant la
validation : c'est toi qui decides, depuis le telephone.

Relance la meme commande apres chaque validation : la tache suivante part.

Detail complet : docs/SCENARIO-SHORT.md
AIDE
    exit 0
fi

# ---- racine du depot et outils --------------------------------------------
RACINE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$RACINE"

if [ -n "${COMMANDER:-}" ]; then
    COMMANDE=$COMMANDER
elif command -v commander >/dev/null 2>&1; then
    COMMANDE=commander
elif [ -x .venv/bin/commander ]; then
    COMMANDE=.venv/bin/commander
elif command -v uv >/dev/null 2>&1; then
    COMMANDE='uv run commander'
else
    printf '%s\n' "La commande « commander » est introuvable." >&2
    printf '%s\n' "Installe le projet (uv sync) ou renseigne COMMANDER." >&2
    exit 1
fi

if [ -n "${PYTHON:-}" ]; then
    INTERPRETE=$PYTHON
elif [ -x .venv/bin/python ]; then
    INTERPRETE=.venv/bin/python
else
    INTERPRETE=python3
fi

# Une variable d'environnement l'emporte sur .env, comme dans le CORE.
lire_config() {
    # $1 = nom de la variable, $2 = valeur par defaut
    eval "valeur=\${$1:-}"
    if [ -z "$valeur" ] && [ -f .env ]; then
        valeur=$(sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" .env | tail -n 1)
        valeur=$(printf '%s' "$valeur" | sed 's/^"//; s/"$//; s/^'"'"'//; s/'"'"'$//')
    fi
    printf '%s' "${valeur:-$2}"
}

DB=$(lire_config AI_COMMANDER_DB data/commander.db)
HEURES_AUTH=$(lire_config AI_COMMANDER_AUTH_APPROVAL_HOURS 24)

if [ "$TYPE_PRODUCTEUR" = llm ]; then
    if [ -z "$(lire_config ANTHROPIC_API_KEY '')" ] && [ -z "$(lire_config GEMINI_API_KEY '')" ]; then
        printf '%s\n' "--llm demande un vrai modele : ajoute ANTHROPIC_API_KEY ou GEMINI_API_KEY dans .env," >&2
        printf '%s\n' "ou lance le scenario sans --llm (producteur simule, aucun cout, aucune cle)." >&2
        exit 1
    fi
fi

# ---- acces en lecture seule a la base (aucune decision n'est prise ici) ----
sql() {
    # $1 = requete, suivants = parametres ; sort une ligne par resultat, tabulee
    "$INTERPRETE" - "$DB" "$@" <<'PY'
import sqlite3
import sys
import urllib.parse

chemin, requete, *parametres = sys.argv[1:]
uri = "file:%s?mode=ro" % urllib.parse.quote(chemin)
try:
    connexion = sqlite3.connect(uri, uri=True)
except sqlite3.Error:
    sys.exit(0)
try:
    lignes = connexion.execute(requete, parametres).fetchall()
except sqlite3.Error:
    sys.exit(0)
for ligne in lignes:
    print("\t".join("" if valeur is None else str(valeur) for valeur in ligne))
PY
}

autorisation_valable() {
    # $1 = action ; sort l'identifiant de l'autorisation encore valable, sinon rien
    "$INTERPRETE" - "$DB" "$PROJET_ID" "$1" "$HEURES_AUTH" <<'PY'
import sqlite3
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

chemin, projet, action, heures = sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4])
uri = "file:%s?mode=ro" % urllib.parse.quote(chemin)
try:
    connexion = sqlite3.connect(uri, uri=True)
    lignes = connexion.execute(
        "SELECT id, decided_at FROM authorizations WHERE project_id = ? AND action = ?"
        " AND decision = 'approuvee' ORDER BY id DESC", (projet, action)).fetchall()
except sqlite3.Error:
    sys.exit(0)
for identifiant, decide in lignes:
    try:
        moment = datetime.fromisoformat(decide)
    except (TypeError, ValueError):
        continue
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - moment < timedelta(hours=heures):
        print(identifiant)
        break
PY
}

# ---- affichage ------------------------------------------------------------
etape() { printf '\n=== %s ===\n' "$*"; }
dire() { printf '%s\n' "$*"; }

afficher_commande() {
    printf '\n$ %s' "$COMMANDE"
    for argument in "$@"; do
        case "$argument" in
            *" "*|*";"*) printf ' "%s"' "$argument" ;;
            *) printf ' %s' "$argument" ;;
        esac
    done
    printf '\n'
}

lancer() {
    # affiche la commande puis l'execute ($COMMANDE peut contenir « uv run commander »)
    afficher_commande "$@"
    $COMMANDE "$@"
}

capturer() {
    # affiche la commande, l'execute et garde sa sortie dans $SORTIE
    afficher_commande "$@"
    SORTIE=$($COMMANDE "$@")
    printf '%s\n' "$SORTIE"
}

identifiant() {
    # extrait le premier « #<n> » d'un texte
    printf '%s\n' "$1" | sed -n 's/.*#\([0-9][0-9]*\).*/\1/p' | head -n 1
}

# ---- le projet et les taches ---------------------------------------------
PROJET="Short Fortnite - Infinite Hours du 2 janvier 2027"
DESCRIPTION="Short vertical sur les Infinite Hours de Fortnite du 2 janvier 2027 : ce qui est sorti aujourd'hui, et ce qu'il faut savoir avant la fin de l'evenement."
OBJECTIF_1="Un short pret a publier sur la chaine, pilote de bout en bout par AI Commander"
OBJECTIF_2="Chaque etape produite, controlee, puis validee par moi"
CONTRAINTE_1="Vertical 9:16"
CONTRAINTE_2="8 a 10 plans par minute, aucun plan fige, aucun plan noir"
CONTRAINTE_3="Sous-titres dans le tiers bas ; chaque nombre et chaque nom propre dit a l'ecran doit etre lisible"
CONTRAINTE_4="Audio a -14 LUFS"
BUDGET=5

TITRE_1="Brief et angle du short"
TITRE_2="Script plan par plan"
TITRE_3="Habillage et fiche de controle de format"

# Les criteres sont ceux du format reel du short. Ce qui se verifie sur un
# texte est ecrit dans le langage de criteres (contient, min_mots) ; ce qui se
# mesure sur le fichier video reste au jugement humain, et le rapport le liste
# a part au lieu de faire semblant de le verifier.
CRITERES_1="contient: ACCROCHE; contient: ANGLE; contient: CIBLE; min_mots: 80; l'accroche se comprend sans le son et tient dans les deux premieres secondes"
CRITERES_2="contient: PLAN 01; contient: DUREE; contient: SOUS-TITRE; min_mots: 150; 8 a 10 plans par minute; aucun plan fige; aucun plan noir; sous-titres dans le tiers bas; chaque nombre et chaque nom propre dit a l'ecran est lisible"
CRITERES_3="contient: -14 LUFS; contient: tiers bas; contient: nom propre; contient: plan noir; min_mots: 100; chaque valeur de la fiche est mesuree sur le fichier final, pas recopiee du brief"

etape "1. Le projet"
PROJET_ID=$(sql "SELECT id FROM projects WHERE name = ? ORDER BY id LIMIT 1" "$PROJET")
if [ -n "$PROJET_ID" ]; then
    dire "Projet deja present : #$PROJET_ID $PROJET (rien n'est recree)."
else
    capturer project-create "$PROJET" -d "$DESCRIPTION"
    PROJET_ID=$(identifiant "$SORTIE")
fi
if [ -z "$PROJET_ID" ]; then
    printf '%s\n' "Le projet n'a pas pu etre cree : rien ne continue." >&2
    exit 1
fi

for objectif in "$OBJECTIF_1" "$OBJECTIF_2"; do
    if [ -z "$(sql "SELECT id FROM objectives WHERE project_id = ? AND text = ?" "$PROJET_ID" "$objectif")" ]; then
        lancer objective-add "$PROJET_ID" "$objectif"
    fi
done
for contrainte in "$CONTRAINTE_1" "$CONTRAINTE_2" "$CONTRAINTE_3" "$CONTRAINTE_4"; do
    if [ -z "$(sql "SELECT id FROM project_constraints WHERE project_id = ? AND text = ?" "$PROJET_ID" "$contrainte")" ]; then
        lancer constraint-add "$PROJET_ID" "$contrainte"
    fi
done
if [ "$(sql "SELECT budget FROM projects WHERE id = ?" "$PROJET_ID")" != "$BUDGET.0" ]; then
    lancer budget-set "$PROJET_ID" "$BUDGET"
fi

etape "2. Les taches, dans l'ordre"
TACHE_1=$(sql "SELECT id FROM tasks WHERE project_id = ? AND title = ? ORDER BY id LIMIT 1" "$PROJET_ID" "$TITRE_1")
if [ -n "$TACHE_1" ]; then
    dire "Tache #$TACHE_1 deja presente : $TITRE_1"
else
    capturer task-add "$PROJET_ID" "$TITRE_1" -c "$CRITERES_1"
    TACHE_1=$(identifiant "$SORTIE")
fi
TACHE_2=$(sql "SELECT id FROM tasks WHERE project_id = ? AND title = ? ORDER BY id LIMIT 1" "$PROJET_ID" "$TITRE_2")
if [ -n "$TACHE_2" ]; then
    dire "Tache #$TACHE_2 deja presente : $TITRE_2"
else
    capturer task-add "$PROJET_ID" "$TITRE_2" -c "$CRITERES_2" --depends "$TACHE_1"
    TACHE_2=$(identifiant "$SORTIE")
fi
TACHE_3=$(sql "SELECT id FROM tasks WHERE project_id = ? AND title = ? ORDER BY id LIMIT 1" "$PROJET_ID" "$TITRE_3")
if [ -n "$TACHE_3" ]; then
    dire "Tache #$TACHE_3 deja presente : $TITRE_3"
else
    capturer task-add "$PROJET_ID" "$TITRE_3" -c "$CRITERES_3" --depends "$TACHE_1"
    TACHE_3=$(identifiant "$SORTIE")
fi
dire "Ordre : #$TACHE_1, puis #$TACHE_2 et #$TACHE_3 (qui attendent sa validation)."

etape "3. Le producteur"
if [ -z "$(sql "SELECT id FROM producers WHERE name = ?" "$NOM_PRODUCTEUR")" ]; then
    lancer producer-add "$NOM_PRODUCTEUR" --kind "$TYPE_PRODUCTEUR" --capabilities redaction --cost "$COUT_PRODUCTEUR"
else
    dire "Producteur deja declare : $NOM_PRODUCTEUR (rien n'est recree)."
fi
lancer producers
dire ""
dire "Producteur retenu pour les trois taches : $NOM_PRODUCTEUR ($TYPE_PRODUCTEUR), capacite redaction,"
dire "cout estime $COUT_PRODUCTEUR par appel. Sur main, le producteur se choisit par mission ;"
dire "le modele d'un producteur llm est celui du .env (AI_COMMANDER_MODEL)."
if [ "$TYPE_PRODUCTEUR" = simulated ]; then
    dire ""
    dire "Producteur simule : il ne redige pas un vrai short, il prouve la chaine (brief, envoi,"
    dire "controle, refus motive, correction). Memes commandes avec --llm, une fois la cle posee."
fi

etape "4. Les autorisations"
DEMANDES=""
ACTION="envoyer_mission:$NOM_PRODUCTEUR"
if [ -z "$(autorisation_valable "$ACTION")" ]; then
    capturer auth-request "$PROJET_ID" "$ACTION"
    DEMANDES="$DEMANDES $(identifiant "$SORTIE")"
else
    dire "Autorisation d'envoi deja valable pour $ACTION."
fi

# Un producteur facture et des prix non renseignes : le CORE exige une
# approbation « cout inconnu » avant le premier appel.
PRIX_IN=$(lire_config AI_COMMANDER_PRICE_IN 0)
PRIX_OUT=$(lire_config AI_COMMANDER_PRICE_OUT 0)
PRIX_CONNUS=0
if awk -v entree="$PRIX_IN" -v sortie="$PRIX_OUT" 'BEGIN { exit !(entree > 0 && sortie > 0) }'; then
    PRIX_CONNUS=1
fi
if [ "$TYPE_PRODUCTEUR" != simulated ] && [ "$PRIX_CONNUS" = 0 ]; then
    dire "Prix non renseignes dans .env : le CORE refusera le premier appel facture sans approbation."
    if [ -z "$(autorisation_valable cout_inconnu)" ]; then
        capturer auth-request "$PROJET_ID" cout_inconnu
        DEMANDES="$DEMANDES $(identifiant "$SORTIE")"
    fi
fi

if [ -n "$DEMANDES" ]; then
    if [ "$TYPE_PRODUCTEUR" = simulated ]; then
        dire ""
        dire "Mode demonstration : ces autorisations ne coutent rien (producteur simule, aucun appel"
        dire "facture), le scenario les approuve pour que la chaine aille au bout sans toi."
        dire "La validation finale, elle, ne sera jamais automatique."
        for demande in $DEMANDES; do
            lancer auth-decide "$demande" approve
        done
    else
        dire ""
        dire "Avec un vrai modele, c'est toi qui approuves : rien ne part sans ta decision."
        for demande in $DEMANDES; do
            dire "    commander auth-decide $demande approve"
        done
        dire "Puis relance ce script."
        exit 3
    fi
fi

# ---- la chaine, tache par tache ------------------------------------------
traiter_tache() {
    # $1 = identifiant de la tache
    tache=$1
    titre=$(sql "SELECT title FROM tasks WHERE id = ?" "$tache")
    etat=$(sql "SELECT status FROM tasks WHERE id = ?" "$tache")
    etape "Tache #$tache : $titre [$etat]"

    case "$etat" in
        validee)
            dire "Deja validee par toi. Rien a faire."
            return 0
            ;;
        a_verifier)
            dire "Controles termines : elle attend TA validation, depuis le telephone."
            return 0
            ;;
        bloquee|annulee)
            dire "Tache $etat : a reprendre a la main, le scenario ne la force pas."
            return 0
            ;;
        a_preparer)
            manquants=""
            for prerequis in $(sql "SELECT depends_on FROM task_deps WHERE task_id = ?" "$tache"); do
                if [ "$(sql "SELECT status FROM tasks WHERE id = ?" "$prerequis")" != "validee" ]; then
                    manquants="$manquants #$prerequis"
                fi
            done
            if [ -n "$manquants" ]; then
                dire "En attente de la validation de$manquants : le CORE refuse de la demarrer avant."
                return 0
            fi
            lancer task-status "$tache" prete
            ;;
    esac

    mission=$(sql "SELECT id FROM missions WHERE task_id = ? ORDER BY id DESC LIMIT 1" "$tache")
    if [ -z "$mission" ]; then
        capturer mission-create "$tache" "$NOM_PRODUCTEUR"
        mission=$(identifiant "$SORTIE")
    else
        dire "Mission #$mission deja creee pour cette tache : elle est reprise, pas dupliquee."
    fi
    brief=$(sql "SELECT brief FROM missions WHERE id = ?" "$mission")
    dire ""
    dire "--- Brief envoye au producteur ---"
    printf '%s\n' "$brief"
    dire "--- fin du brief ---"

    essai=1
    while [ "$essai" -le 3 ]; do
        etat_mission=$(sql "SELECT status FROM missions WHERE id = ?" "$mission")
        case "$etat_mission" in
            prete|erreur) lancer mission-run "$mission" ;;
        esac
        lancer evaluate "$mission"
        verdict=$(sql "SELECT e.status FROM evaluations e JOIN deliverables d ON d.id = e.deliverable_id WHERE d.mission_id = ? ORDER BY e.id DESC LIMIT 1" "$mission")
        if [ "$verdict" = "echec" ] && [ "$essai" -lt 3 ]; then
            dire ""
            dire "Verdict : echec. Le CORE ne corrige rien de lui-meme : il prepare une correction"
            dire "limitee aux ecarts constates, puis la meme mission repart."
            lancer correct "$mission"
            essai=$((essai + 1))
            continue
        fi
        break
    done

    etat=$(sql "SELECT status FROM tasks WHERE id = ?" "$tache")
    dire ""
    dire "Verdict final de la tache #$tache : $verdict (etat : $etat)."
    if [ "$etat" = "a_verifier" ]; then
        dire "Les controles automatiques sont passes ; ce qui reste est a ton jugement,"
        dire "et c'est toi qui valides."
    fi
}

for tache in "$TACHE_1" "$TACHE_2" "$TACHE_3"; do
    traiter_tache "$tache"
done

# ---- ou en est la chaine --------------------------------------------------
etape "5. Etat du projet"
lancer show "$PROJET_ID"
lancer bilan "$PROJET_ID" --court

etape "6. Ce qu'il te reste a faire"
en_attente=""
for tache in "$TACHE_1" "$TACHE_2" "$TACHE_3"; do
    if [ "$(sql "SELECT status FROM tasks WHERE id = ?" "$tache")" = "a_verifier" ]; then
        en_attente="$en_attente  #$tache $(sql "SELECT title FROM tasks WHERE id = ?" "$tache")\n"
    fi
done
if [ -z "$en_attente" ]; then
    dire "Rien n'attend ta validation : tout est valide ou bloque. Relance « commander bilan $PROJET_ID »."
    exit 0
fi
dire "Taches a valider :"
printf '%b\n' "$en_attente"
dire ""
dire "Depuis le telephone (une seule fois sur la machine qui heberge AI Commander) :"
dire "  PYTHONPATH=src python3 -m ai_commander.interfaces.server.api token-create --name telephone"
dire "  PYTHONPATH=src python3 -m ai_commander.interfaces.server.api serve --port 8770"
dire "puis l'app (ou la page mobile) pointe sur cette adresse : la file montre la tache,"
dire "le livrable, les controles, et les points laisses a ton jugement."
dire ""
dire "Ensuite, relance la meme commande : la tache suivante part."
dire "Sans telephone : commander validate <tache>"
