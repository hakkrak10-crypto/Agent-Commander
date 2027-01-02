# AI Commander — application Android

Une seule chose : **valider depuis le telephone** les taches qui attendent une
decision. L'app consomme l'API HTTP d'AI Commander (`docs/API-HTTP.md`) et ne
modifie rien d'autre. Elle ne peut pas desserrer une regle du serveur : aucun
ecran n'accorde une autorisation, ne change un budget, un mode ou un plan, ne
leve l'arret d'urgence et ne valide en force.

## Installer l'APK

1. Recuperer l'artefact `ai-commander-debug-apk` produit par le workflow
   GitHub Actions « APK Android (debug) », ou l'APK `app-debug.apk` d'une
   compilation locale.
2. Le transferer sur le telephone (cable, Drive, Telegram a soi-meme).
3. Ouvrir le fichier : Android demande d'autoriser l'installation depuis cette
   source. Accepter pour ce fichier seulement.
4. Lancer **AI Commander**.

C'est un APK de **debug** : il n'est pas signe pour le Play Store et Android
affichera l'avertissement habituel. C'est normal pour un usage personnel.

## Premier lancement

Deux champs, une fois :

- **Adresse du serveur** : celle du proxy public qui termine le TLS, par
  exemple `https://commander.example.com`. Sans schema, `https://` est ajoute.
- **Jeton** : celui de `api token-create --name telephone`. Il ne s'affiche
  qu'une seule fois, cote serveur. En cas de perte du telephone :
  `api token-revoke --id N`.

Le bouton **Tester la connexion** appelle `/api/v1/health` et affiche la version
du serveur et l'etat de l'arret d'urgence.

## Ce que l'app fait

- La **file de validation** : les taches au statut `a_verifier`, calculee par
  le serveur. C'est la meme file que `commander bilan` et `commander validate`,
  pas une seconde liste.
- Pour chaque tache : le **livrable complet**, les **controles** (reussis, en
  echec, non verifiables), les **criteres laisses au jugement humain**, ce qui
  **manque**, et la coherence entre l'annonce du producteur et les controles.
- La case « j'ai lu le livrable et ses manques » puis le bouton **Valider**, qui
  envoie `livrable_id` + `evaluation_id` + `confirme`. Le bouton reste desactive
  tant que la case n'est pas cochee.
- Si le livrable ou l'evaluation a change entre l'affichage et le clic, le
  serveur repond 409 : l'app affiche l'erreur, decoche la case et propose de
  recharger la file. On ne valide jamais ce qu'on n'a pas lu.

## Notifications

Une verification en arriere-plan toutes les **15 minutes** (WorkManager), sans
Firebase et sans compte Google : rien a creer cote serveur, et aucune donnee ne
part chez un tiers. Si le total de taches a valider change, une notification
arrive ; toucher la notification ouvre la file.

Deux limites honnetes :

- Android peut espacer la verification quand le telephone dort (Doze) ou si la
  batterie est economisee. Ce n'est pas un reveil a l'heure exacte.
- La notification dit combien de taches attendent, jamais ce qu'elles
  contiennent : le livrable ne sort pas dans la barre de notification.

Un push instantane demanderait Firebase (compte Google) : ce n'est pas fait, et
ce serait une deuxieme etape.

## Securite

- Le jeton est stocke **chiffre** dans les preferences privees de l'app :
  AES/GCM, IV aleatoire a chaque ecriture, et la cle vit dans le magasin de cles
  Android (`data/CleJeton.kt`), pas dans les preferences. Un telephone derobe,
  ou une sauvegarde des preferences, ne donne donc pas le jeton. Un jeton ecrit
  par une version anterieure est rechiffre a la premiere lecture, puis l'ancienne
  valeur en clair est effacee. Il n'est jamais dans le journal, jamais dans une
  notification, jamais dans une URL.
- Le `http://` en clair n'est accepte que pour une adresse locale ou privee
  (127.0.0.1, localhost, `::1`, 10.x, 172.16 a 172.31, 192.168.x). Pour tout le
  reste, `https://` est la seule option : l'ecran de reglages refuse d'enregistrer
  l'adresse, et `ApiClient` refuse la requete meme si l'adresse a ete forcee
  autrement. En usage normal, le serveur est derriere un proxy TLS (Caddy) et
  l'adresse est en `https://`.
- `android:usesCleartextTraffic="true"` reste necessaire pour joindre un serveur
  local en http ; la restriction reelle est dans le code, parce que la
  configuration reseau d'Android ne sait pas exprimer une plage d'adresses
  privees.
- Les livrables viennent d'un modele : ils sont affiches en texte, jamais
  interpretes.

## Construire

```bash
cd android
./gradlew assembleDebug        # APK : app/build/outputs/apk/debug/app-debug.apk
./gradlew testDebugUnitTest    # tests JVM (file, adresse du serveur, chiffrement du jeton)
```

Le SDK Android n'est pas necessaire sur la machine de developpement pour
l'APK : le workflow `.github/workflows/android-debug.yml` compile sur GitHub et
publie l'artefact. Il faut un runner avec JDK 17 (AGP 8.5.2, Gradle 8.7).

## Structure

```
app/src/main/java/com/aicommander/mobile/
  data/Settings.kt        adresse + jeton chiffre, rien d'autre
  data/AdresseServeur.kt  normalisation, https partout sauf adresse locale ou privee
  data/JetonChiffre.kt    enveloppe AES/GCM du jeton (v1:iv||chiffre||etiquette)
  data/CleJeton.kt        cle AES dans le magasin de cles Android
  net/ApiClient.kt        HttpURLConnection, /api/v1, Bearer
  model/Models.kt         objets de l'API -> objets Kotlin (file, livrable, evaluation, manques)
  ui/MainActivity.kt      la file
  ui/DetailActivity.kt    livrable, manques, case, validation
  ui/SettingsActivity.kt  adresse, jeton, test de connexion
  work/InboxWorker.kt     verification en arriere-plan
  work/Scheduler.kt       travail periodique de 15 minutes
  work/Notifications.kt   canal et notification unique
```
