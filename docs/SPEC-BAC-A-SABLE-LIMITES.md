# Specification : plafonds de processus et d'espace disque dans le bac a sable

Etat : implemente dans `src/ai_commander/execution/sandbox.py`.
Concerne toute execution de code passee par `CommandGateway` (critere
`executer_ok`, commande `commander executer`, API HTTP).

## 1. Le probleme

Le bac a sable isolait deja le code (bubblewrap : `/usr` en lecture seule, seul
le dossier du livrable visible, pas de reseau) et bornait le CPU, la memoire, la
taille d'un fichier et la duree. Deux trous restaient ouverts, et aucune des
limites existantes ne les couvrait :

| Menace | Pourquoi les limites existantes ne suffisent pas |
|---|---|
| Fourche qui se multiplie | `RLIMIT_CPU` et la duree bornent le temps, pas le nombre de processus. Une fourche qui dort ou qui attend ne consomme presque pas de CPU, mais sature la table des processus et la memoire de la machine. |
| Remplissage du disque | `RLIMIT_FSIZE` borne chaque fichier (10 Mo), pas le total. Mille fichiers de 10 Mo remplissent 10 Go. Et beaucoup de fichiers vides epuisent les inodes sans ecrire un octet. |

## 2. Mecanismes retenus, et pourquoi

### 2.1 Nombre de processus : un chien de garde, mesure toutes les 5 ms

- Le chien de garde compte les descendants reels de l'arbre
  (`/proc/<pid>/task/*/children` : l'arbre qu'on a lance, jamais les processus
  des autres) et tue a 80 % du plafond.
- Pourquoi 80 % et pas 100 % : a 100 % une fourche est refusee par le noyau et
  l'execution meurt sur un code d'erreur quelconque, sans dire pourquoi. A 80 %,
  c'est le bac a sable qui tue, et la cause est nommee.

Pourquoi pas `RLIMIT_NPROC` : le noyau le compte par identifiant utilisateur
reel, pas par arbre. Pose avant bubblewrap, il empeche bwrap lui-meme de
demarrer des que l'utilisateur a deja ce nombre de processus (`bwrap: Creating
new namespace failed: Resource temporarily unavailable`, mesure sur cette
machine avec 64 processus deja lances par l'utilisateur) ; pose plus haut, il
bloquerait les autres processus de l'utilisateur pendant toute l'execution. Un
plafond par arbre demande des cgroups (`pids.max`), donc root ou une delegation
systemd que rien ne garantit. bubblewrap n'a pas non plus d'option d'rlimit
(`--rlimit` n'existe pas dans 0.6.1).

Consequence assumee : entre deux mesures, une fourche tres rapide peut creer
quelques dizaines de processus avant la coupure (un `os.fork` en Python coute
de l'ordre de 100 µs, soit quelques dizaines d'appels dans une fenetre de 5 ms). Une fois la coupure faite, l'arbre entier meurt d'un coup : `SIGKILL`
sur bwrap, puis `--die-with-parent` et l'espace de noms de PID.

### 2.2 Espace disque : chien de garde, trois mesures

1. Toutes les 5 ms, l'espace libre du systeme de fichiers qui porte le dossier
   visible. Sous le plancher (`AI_COMMANDER_SANDBOX_MIN_FREE_MB`), on tue. C'est
   la protection de la machine, et c'est celle qui compte le plus.
2. Toutes les 5 ms, la chute d'espace libre depuis le demarrage : au-dela du
   plafond, on tue. Le code n'ecrit que dans le dossier visible et dans un `/tmp`
   en memoire borne par bwrap, donc cette chute vient de lui.
3. Toutes les 50 ms, le parcours du dossier visible : octets reels et nombre de
   fichiers. C'est la mesure exacte ; c'est elle qui nomme `disque` ou `fichiers`.

Pourquoi pas un quota : il demande root (loop device, quota de projet), et un
dossier monte en bind ne se quota pas. Pourquoi pas un tmpfs borne sur le dossier
de travail : les livrables disparaitraient a la sortie du bac a sable. Pourquoi
pas `io.max` d'un cgroup : il borne un debit, pas un total.

Le nombre de fichiers est mesure separement parce qu'un fichier vide n'occupe
aucun octet mais consomme un inode.

### 2.3 Ce qui ne change pas

`RLIMIT_CPU`, `RLIMIT_AS` (memoire), `RLIMIT_FSIZE` (10 Mo par fichier), la duree
maximale, le `/tmp` en tmpfs de 64 Mo, la liste blanche de commandes, les options
`-c` et `-m` refusees, les chemins bornes au dossier, et le refus d'executer sans
bubblewrap fonctionnel.

## 3. Valeurs par defaut et reglages

| Limite | Mecanisme | Defaut | Reglage |
|---|---|---|---|
| Nombre de processus | chien de garde, mesure toutes les 5 ms, coupure a 80 % | 64 | `AI_COMMANDER_SANDBOX_MAX_PROCESSES` |
| Espace disque total | chien de garde (espace libre 5 ms, mesure exacte 50 ms) | 256 Mo | `AI_COMMANDER_SANDBOX_MAX_DISK_MB` |
| Nombre de fichiers | chien de garde | 2000 | `AI_COMMANDER_SANDBOX_MAX_FILES` |
| Espace libre garde sur la machine | plancher, verifie avant et pendant | 1024 Mo | `AI_COMMANDER_SANDBOX_MIN_FREE_MB` |
| Taille d'un fichier | `RLIMIT_FSIZE` | 10 Mo | argument `max_file_mb` |
| Memoire | `RLIMIT_AS` | 512 Mo | argument `memory_mb` |
| CPU | `RLIMIT_CPU` | duree + 1 s | argument `timeout` |
| Duree | horloge du chien de garde | 10 s | argument `timeout` |

Regle de lecture : une variable absente, nulle, negative ou illisible retombe sur
le defaut. Une valeur mal remplie ne peut pas lever un plafond par accident.

Les plafonds de processus et de disque sont nouveaux : ils ont une variable
d'environnement. Les quatre autres gardent leurs arguments de constructeur, pour
ne pas changer un comportement deja teste.

## 4. Ce qui se passe quand une limite est atteinte

- `ExecResult.limit_reached` vaut `processus`, `disque`, `fichiers`,
  `espace_libre` ou `duree` ; `ExecResult.limit_text` donne la phrase lisible.
- `ExecResult.ok` est faux.
- L'arbre entier est tue : `SIGKILL` sur bwrap, puis `--die-with-parent` et
  l'espace de noms de PID emportent le reste. Aucun processus ne survit.
- Le journal du projet note la cause :
  `commande_terminee ... -> code -9 (Limite d'espace disque atteinte)`.
- L'evaluation rend `echec` avec cette phrase comme observation, jamais un
  plantage ni un code de sortie muet.
- Si le dossier est deja au-dela du plafond, ou si la machine n'a plus le
  plancher d'espace libre, l'execution est refusee avant de demarrer, avec un
  `SandboxError` qui dit lequel des deux et de combien.

## 5. Ce que ca ne couvre pas

- Ce n'est pas une machine virtuelle : le noyau reste partage.
- Pas de cgroups : pas de limite de memoire residente pour l'arbre entier, pas
  d'OOM isole. `RLIMIT_AS` borne l'espace d'adressage de chaque processus.
- Le plafond disque est un seuil de coupure, pas un quota : entre deux mesures,
  l'ecriture continue. Mesure ici sur ext4 avec cache d'ecriture : 24 Mo de
  depassement au-dela d'un plafond de 8 Mo, 93 Mo sur un coureur CI plus rapide
  avant que la mesure soit resserree de 100 a 5 ms. Le plancher d'espace libre est la
  vraie protection de la machine.
- Le `/tmp` du bac a sable est un tmpfs de 64 Mo : il consomme de la memoire et
  n'entre pas dans le plafond disque, puisque bwrap le borne deja.
- Un processus qui se detacherait de l'arbre (double fourche et `setsid`) sort du
  decompte du chien de garde ; il reste dans l'espace de noms de PID, donc tue
  avec lui quand bwrap tombe. Il peut donc survivre a la coupure du plafond de
  processus tant que l'execution dure, mais pas au dela.
- Le plafond de processus n'est pas un plafond noyau : sans cgroups, il n'en
  existe pas par arbre (voir 2.1).
- bubblewrap 0.8 ou plus est exige (option `--size` du tmpfs). Avec un bwrap plus
  ancien, l'execution est refusee et le message dit pourquoi (`Unknown option
  --size` par exemple), au lieu d'un refus muet.

## 6. Tests

- `tests/safety/test_safety.py::SandboxLimitTest` (avec bwrap) : fourche qui se
  multiplie, remplissage par beaucoup de fichiers, plafond du nombre de fichiers,
  fichier unique trop gros, refus de demarrer (espace libre insuffisant, dossier
  deja au-dela), et execution normale sous tous les plafonds. Chaque test verifie
  qu'une execution normale repasse juste apres : c'est la preuve que ni la
  machine ni le lanceur de tests n'ont ete emportes.
- `tests/unit/test_sandbox_limits.py` (sans bwrap, donc execute partout) : lecture
  des variables d'environnement, mesure du dossier, comptage de l'arbre de
  processus, refus d'executer sans isolation.

La fourche du test dort 20 ms entre deux creations : elle verifie qu'une evasion
echoue proprement, elle ne cherche pas a saturer la machine qui l'execute. Le
chien de garde la contient de toute facon.
