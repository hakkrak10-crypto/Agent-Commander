"use strict";

/* AI COMMANDER — page d'action pour le telephone.
   Aucune donnee n'est inseree en HTML : tout passe par textContent, y compris
   le contenu des livrables, qui vient d'un modele et reste non fiable. */

const CLE_JETON = "ai-commander.jeton";

const LIBELLES = {
  a_preparer: "à préparer",
  prete: "prête",
  resultat_recu: "résultat reçu",
  a_verifier: "à vérifier",
  a_corriger: "à corriger",
  validee: "validée",
  bloquee: "bloquée",
  annulee: "annulée",
  envoyee: "envoyée",
  erreur: "erreur",
  non_examine: "non examiné",
  examen_partiel: "examen partiel",
  echec: "échec",
  controles_reussis: "contrôles réussis",
  valide_utilisateur: "validé par toi",
  non_verifiable: "non vérifiable",
};

const CLASSE_STATUT = {
  validee: "ok",
  controles_reussis: "ok",
  valide_utilisateur: "ok",
  a_verifier: "attente",
  a_corriger: "attente",
  prete: "bleu",
  envoyee: "bleu",
  resultat_recu: "bleu",
  echec: "ko",
  erreur: "ko",
  bloquee: "ko",
};

const etat = {
  jeton: localStorage.getItem(CLE_JETON) || "",
  vue: "connexion",
  file: [],
  projets: [],
  projet: null,
  bilan: null,
  journal: null,
  plan: null,
  couts: null,
  sante: null,
  modeles: null,
  modeleProjet: null,
  modeleTache: null,
  tachesModeles: [],
};

/* ---------- petits outils DOM ---------- */

function $(selecteur, racine) {
  return (racine || document).querySelector(selecteur);
}

function el(balise, attributs, ...enfants) {
  const noeud = document.createElement(balise);
  for (const [cle, valeur] of Object.entries(attributs || {})) {
    if (valeur === null || valeur === undefined || valeur === false) continue;
    if (cle === "classe") noeud.className = valeur;
    else if (cle === "texte") noeud.textContent = valeur;
    else if (cle.startsWith("on")) noeud.addEventListener(cle.slice(2), valeur);
    else noeud.setAttribute(cle, valeur === true ? "" : valeur);
  }
  for (const enfant of enfants.flat()) {
    if (enfant === null || enfant === undefined || enfant === false) continue;
    noeud.append(enfant instanceof Node ? enfant : document.createTextNode(String(enfant)));
  }
  return noeud;
}

function pastille(valeur) {
  const libelle = LIBELLES[valeur] || valeur || "?";
  return el("span", { classe: "pastille " + (CLASSE_STATUT[valeur] || ""), texte: libelle });
}

function montant(valeur) {
  return valeur === null || valeur === undefined ? "aucun" : Number(valeur).toFixed(2);
}

function dateCourte(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function nouvelleCle() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
  return String(Date.now()) + "-" + Math.random().toString(16).slice(2);
}

/* ---------- reseau ---------- */

async function api(chemin, options) {
  options = options || {};
  const entetes = Object.assign({ Authorization: "Bearer " + etat.jeton }, options.entetes || {});
  let corps;
  if (options.corps !== undefined) {
    entetes["Content-Type"] = "application/json";
    corps = JSON.stringify(options.corps);
  }
  let reponse;
  try {
    reponse = await fetch("/api/v1" + chemin, {
      method: options.methode || "GET",
      headers: entetes,
      body: corps,
      cache: "no-store",
    });
  } catch (erreur) {
    throw new Error("Réseau indisponible.");
  }
  let donnees = null;
  try { donnees = await reponse.json(); } catch (erreur) { donnees = null; }
  if (reponse.status === 401) {
    deconnecter("Jeton refusé ou révoqué.");
    throw new Error("Jeton refusé.");
  }
  if (!reponse.ok) {
    const message = (donnees && donnees.erreur) || "Erreur HTTP " + reponse.status;
    const erreur = new Error(message);
    erreur.statut = reponse.status;
    erreur.code = donnees && donnees.code;
    throw erreur;
  }
  return donnees;
}

/* ---------- bandeau ---------- */

let minuteurBandeau = null;

function bandeau(message, genre, duree) {
  const zone = $("#bandeau");
  zone.textContent = message;
  zone.className = "bandeau " + (genre || "info");
  zone.hidden = false;
  if (minuteurBandeau) clearTimeout(minuteurBandeau);
  minuteurBandeau = setTimeout(() => { zone.hidden = true; }, duree || 5000);
}

/* ---------- navigation ---------- */

function afficherVue(nom) {
  etat.vue = nom;
  const sections = {
    connexion: "vue-connexion",
    file: "vue-file",
    projets: "vue-projets",
    projet: "vue-projet",
    modeles: "vue-modeles",
    reglages: "vue-reglages",
  };
  for (const [cle, id] of Object.entries(sections)) {
    $("#" + id).hidden = cle !== nom;
  }
  $("#nav").hidden = !etat.jeton;
  const cible = nom === "projet" ? "projets" : nom;
  for (const bouton of document.querySelectorAll("#nav button")) {
    bouton.classList.toggle("actif", bouton.dataset.vue === cible);
  }
  $("#sous-titre").textContent =
    nom === "projet" && etat.projet ? etat.projet.projet.nom : "API";
  window.scrollTo({ top: 0 });
}

async function allerA(vue) {
  try {
    if (vue === "file") {
      await chargerFile();
      rendreFile();
    } else if (vue === "projets") {
      await chargerProjets();
      rendreProjets();
    } else if (vue === "modeles") {
      await ouvrirModeles();
    } else if (vue === "reglages") {
      await ouvrirReglages();
    }
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 9000);
  }
  afficherVue(vue);
}

/* ---------- session ---------- */

function deconnecter(message) {
  etat.jeton = "";
  etat.file = [];
  etat.projets = [];
  etat.projet = null;
  localStorage.removeItem(CLE_JETON);
  $("#nav").hidden = true;
  afficherVue("connexion");
  if (message) bandeau(message, "erreur", 8000);
}

async function demarrerSession() {
  etat.sante = await api("/health");
  await chargerFile();
  rendreFile();
  afficherVue("file");
}

async function connecter(valeur) {
  const jeton = (valeur || "").trim();
  if (!jeton) throw new Error("Jeton vide.");
  const ancien = etat.jeton;
  etat.jeton = jeton;
  try {
    await demarrerSession();
  } catch (erreur) {
    etat.jeton = ancien;
    throw new Error(erreur.message || "Connexion refusée.");
  }
  localStorage.setItem(CLE_JETON, jeton);
  $("#erreur-connexion").hidden = true;
}

/* ---------- file de validation ---------- */

async function chargerFile() {
  const donnees = await api("/inbox");
  etat.file = donnees.file || [];
  const compteur = $("#compteur-file");
  compteur.textContent = String(etat.file.length);
  compteur.hidden = etat.file.length === 0;
}

function rendreFile() {
  const zone = $("#vue-file");
  zone.replaceChildren();
  if (!etat.file.length) {
    zone.append(el("div", { classe: "carte vide" },
      el("p", { texte: "Rien à valider." }),
      el("p", { classe: "aide", texte: "Les tâches contrôlées qui attendent ta décision apparaîtront ici. C'est la même file que sur le serveur." })));
    return;
  }
  zone.append(el("p", { classe: "aide", texte: etat.file.length + " tâche(s) attendent ta décision." }));
  for (const item of etat.file) zone.append(carteValidation(item));
}

function carteValidation(item) {
  const tache = item.tache;
  const livrable = item.livrable;
  const evaluation = item.evaluation;
  const resume = item.resume_controles || { ok: 0, echec: 0, non_verifiable: 0, a_juger: 0 };

  const caseLue = el("input", { type: "checkbox" });
  const bouton = el("button", { type: "button", classe: "principal", texte: "Valider la tâche", disabled: true });
  caseLue.addEventListener("change", () => { bouton.disabled = !(caseLue.checked && item.prete_a_valider); });
  bouton.addEventListener("click", () => validerTache(item));

  const carte = el("article", { classe: "carte" },
    el("div", { classe: "ligne" },
      el("span", { classe: "pastille bleu", texte: item.projet.nom }),
      pastille(tache.statut)),
    el("h2", { texte: "#" + tache.id + " " + tache.titre }),
    el("p", { classe: "meta", texte: "Mission #" + (item.mission ? item.mission.id : "?") +
      (livrable ? " · livrable v" + livrable.version + " (" + livrable.mots + " mots, " + dateCourte(livrable.cree_le) + ")" : " · aucun livrable") })
  );

  if (tache.criteres) {
    carte.append(el("details", {},
      el("summary", { texte: "Critères d'acceptation" }),
      el("pre", { classe: "bilan", texte: tache.criteres })));
  }

  if (livrable) {
    carte.append(el("details", {},
      el("summary", { texte: "Lire le livrable (v" + livrable.version + ")" }),
      el("pre", { classe: "livrable", texte: livrable.contenu })));
  }

  carte.append(el("h3", { texte: "Ce qui manque" }));
  if (item.manques && item.manques.length) {
    const liste = el("ul", { classe: "manques" });
    for (const manque of item.manques) {
      liste.append(el("li", { classe: manque.type },
        manque.critere || "critère",
        el("span", { texte: manque.observation || "" })));
    }
    carte.append(liste);
  } else if (evaluation) {
    carte.append(el("p", { classe: "aide", texte: "Aucun écart automatique. Les critères laissés à ton jugement restent ta décision." }));
  } else {
    carte.append(el("p", { classe: "aide", texte: item.raison_blocage || "Pas encore d'évaluation." }));
  }

  carte.append(el("p", { classe: "meta",
    texte: "Contrôles : " + resume.ok + " réussi(s), " + resume.echec + " en échec, " +
      resume.non_verifiable + " non vérifiable(s), " + resume.a_juger + " à juger." }));

  if (item.coherence) carte.append(el("p", { classe: "aide", texte: item.coherence }));

  if (!item.prete_a_valider) {
    carte.append(el("p", { classe: "erreur", texte: "Validation impossible : " + (item.raison_blocage || "condition non remplie") + "." }));
    bouton.disabled = true;
    carte.append(bouton);
    return carte;
  }

  carte.append(el("label", { classe: "case" }, caseLue,
    el("span", { texte: "J'ai lu le livrable et ses manques, et je valide en connaissance de cause." })));
  carte.append(bouton);
  return carte;
}

async function validerTache(item) {
  const livrable = item.livrable;
  const evaluation = item.evaluation;
  const resume = item.resume_controles || { ok: 0, echec: 0 };
  const question = "Valider « " + item.tache.titre + " » ?\n\n" +
    "Livrable v" + livrable.version + " · contrôles : " + resume.ok + " réussi(s), " +
    resume.echec + " en échec, " + (item.manques ? item.manques.length : 0) + " point(s) à juger.\n\n" +
    "La validation est définitive dans la base et débloque les tâches suivantes.";
  if (!window.confirm(question)) return;
  try {
    await api("/tasks/" + item.tache.id + "/validate", {
      methode: "POST",
      corps: { confirme: true, livrable_id: livrable.id, evaluation_id: evaluation.id },
    });
    bandeau("Tâche #" + item.tache.id + " validée.", "ok", 5000);
    await chargerFile();
    rendreFile();
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 12000);
    if (erreur.statut === 409) {
      try { await chargerFile(); rendreFile(); } catch (ignore) {}
    }
  }
}

/* ---------- projets ---------- */

async function chargerProjets() {
  const donnees = await api("/projects");
  etat.projets = donnees.projets || [];
}

function rendreProjets() {
  const zone = $("#vue-projets");
  zone.replaceChildren();
  if (!etat.projets.length) {
    zone.append(el("div", { classe: "carte vide" },
      el("p", { texte: "Aucun projet." }),
      el("p", { classe: "aide", texte: "Crée un projet depuis le serveur : commander project-create." })));
    return;
  }
  for (const projet of etat.projets) {
    zone.append(el("article", { classe: "carte" },
      el("div", { classe: "ligne" },
        el("h2", { texte: projet.nom }),
        projet.a_valider ? el("span", { classe: "pastille attente", texte: projet.a_valider + " à valider" }) : pastille(projet.mode)),
      projet.description ? el("p", { classe: "aide", texte: projet.description }) : null,
      el("p", { classe: "meta", texte: projet.taches + " tâche(s) · budget " + montant(projet.budget) +
        " · dépensé " + montant(projet.depense) + " · mode " + projet.mode }),
      el("div", { classe: "actions" },
        el("button", { type: "button", classe: "principal", texte: "Ouvrir", onclick: () => ouvrirProjet(projet.id) }))
    ));
  }
}

async function ouvrirProjet(id) {
  etat.projet = await api("/projects/" + id);
  etat.bilan = null;
  etat.journal = null;
  etat.plan = null;
  etat.couts = null;
  try { etat.bilan = await api("/projects/" + id + "/bilan"); } catch (erreur) {}
  try { etat.journal = await api("/projects/" + id + "/log?limite=60"); } catch (erreur) {}
  try { etat.couts = await api("/projects/" + id + "/cost"); } catch (erreur) {}
  try { etat.plan = await api("/projects/" + id + "/plan"); } catch (erreur) {}
  rendreProjet();
  afficherVue("projet");
}

function rendreProjet() {
  const zone = $("#vue-projet");
  zone.replaceChildren();
  if (!etat.projet) return;
  const projet = etat.projet;
  const taches = projet.taches || [];
  const aValider = taches.filter((t) => t.statut === "a_verifier").length;
  const enCours = taches.filter((t) => ["prete", "resultat_recu", "a_corriger"].includes(t.statut)).length;

  zone.append(el("article", { classe: "carte" },
    el("div", { classe: "ligne" },
      el("h2", { texte: projet.projet.nom }),
      el("span", { classe: "pastille bleu", texte: "mode " + projet.mode })),
    projet.projet.description ? el("p", { classe: "aide", texte: projet.projet.description }) : null,
    projet.arret_urgence ? el("p", { classe: "erreur", texte: "Arrêt d'urgence actif : rien ne part. Reprise sur le serveur (commander resume)." }) : null,
    el("div", { classe: "grille" },
      el("div", { classe: "chiffre" }, el("b", { texte: montant(projet.depense) }), el("span", { texte: "dépensé" })),
      el("div", { classe: "chiffre" }, el("b", { texte: montant(projet.budget) }), el("span", { texte: "budget" })),
      el("div", { classe: "chiffre" }, el("b", { texte: String(aValider) }), el("span", { texte: "à valider" })),
      el("div", { classe: "chiffre" }, el("b", { texte: String(enCours) }), el("span", { texte: "en cours" }))),
    el("div", { classe: "actions" },
      el("button", { type: "button", texte: "Rafraîchir", onclick: () => ouvrirProjet(projet.projet.id).catch((e) => bandeau(e.message, "erreur")) }))
  ));

  if (etat.bilan && etat.bilan.texte) {
    zone.append(el("details", { classe: "carte" },
      el("summary", { texte: "Bilan : " + (etat.bilan.bilan.etat || "") }),
      el("pre", { classe: "bilan", texte: etat.bilan.texte })));
  }

  const carteTaches = el("article", { classe: "carte" }, el("h2", { texte: "Tâches" }));
  if (!taches.length) carteTaches.append(el("p", { classe: "aide", texte: "Aucune tâche." }));
  for (const tache of taches) carteTaches.append(ligneTache(tache, projet));
  zone.append(carteTaches);

  zone.append(carteMissions(projet));
  zone.append(carteAutorisations(projet));
  zone.append(carteCouts(etat.couts));
  zone.append(carteJournal(etat.journal));
  if (etat.plan && etat.plan.plan) {
    zone.append(el("details", { classe: "carte" },
      el("summary", { texte: "Plan proposé, en attente de décision" }),
      el("pre", { classe: "bilan", texte: etat.plan.texte }),
      el("p", { classe: "aide", texte: "Accepter ou refuser un plan reste sur le serveur (commander plan-accept / plan-reject)." })));
  }
}

function ligneTache(tache, projet) {
  const actions = el("div", { classe: "actions" });

  if (tache.statut === "a_preparer") {
    if (tache.prerequis_manquants && tache.prerequis_manquants.length) {
      actions.append(el("span", { classe: "aide", texte: "en attente de la validation de " +
        tache.prerequis_manquants.map((n) => "#" + n).join(", ") }));
    } else {
      actions.append(el("button", { type: "button", texte: "Marquer prête",
        onclick: () => changerStatut(tache.id, "prete") }));
    }
  }
  if (tache.statut === "prete" && !tache.mission) {
    const producteurs = projet.producteurs || [];
    if (producteurs.length) {
      const choix = el("select", { "aria-label": "Producteur" });
      for (const producteur of producteurs) choix.append(el("option", { value: producteur.nom, texte: producteur.nom }));
      actions.append(choix, el("button", { type: "button", texte: "Créer la mission",
        onclick: () => creerMission(tache.id, choix.value) }));
    } else {
      actions.append(el("span", { classe: "aide", texte: "Aucun producteur déclaré (sur le serveur)." }));
    }
  }
  if (tache.statut === "prete" && tache.mission) {
    actions.append(el("button", { type: "button", classe: "principal", texte: "Envoyer la mission",
      onclick: () => lancerJob("/missions/" + tache.mission.id + "/run", {}, "Envoi") }));
  }
  if (tache.statut === "resultat_recu") {
    actions.append(el("button", { type: "button", classe: "principal", texte: "Évaluer le livrable",
      onclick: () => lancerJob("/missions/" + tache.mission.id + "/evaluate", {}, "Évaluation") }));
  }
  if (tache.statut === "a_corriger") {
    actions.append(el("button", { type: "button", texte: "Préparer la correction",
      onclick: () => corriger(tache.mission.id) }));
  }
  if (tache.statut === "a_verifier") {
    actions.append(el("button", { type: "button", classe: "principal", texte: "Aller à la file",
      onclick: () => allerA("file") }));
  }

  return el("div", { classe: "tache" },
    el("div", { classe: "ligne" },
      el("strong", { texte: "#" + tache.id + " " + tache.titre }),
      pastille(tache.statut)),
    el("p", { classe: "meta", texte: (tache.prerequis.length ? "après " + tache.prerequis.join(", ") + " · " : "") +
      (tache.mission ? "mission #" + tache.mission.id + " · " + (tache.evaluation ? "contrôle : " + (LIBELLES[tache.evaluation.statut] || tache.evaluation.statut) : "pas encore contrôlé") : "aucune mission") }),
    actions);
}

function carteMissions(projet) {
  const missions = projet.missions || [];
  const carte = el("article", { classe: "carte" }, el("h2", { texte: "Missions" }));
  if (!missions.length) {
    carte.append(el("p", { classe: "aide", texte: "Aucune mission." }));
    return carte;
  }
  for (const mission of missions) {
    const details = el("details", {},
      el("summary", { texte: "Mission #" + mission.id + " · tâche #" + mission.tache_id + " · tentative " + mission.tentative + " · " + (LIBELLES[mission.statut] || mission.statut) }));
    details.addEventListener("toggle", () => {
      if (details.open && !details.dataset.charge) {
        details.dataset.charge = "1";
        chargerMission(mission.id, details).catch((erreur) => {
          details.dataset.charge = "";
          bandeau(erreur.message, "erreur");
        });
      }
    });
    carte.append(details);
  }
  return carte;
}

async function chargerMission(id, conteneur) {
  const donnees = await api("/missions/" + id);
  const mission = donnees.mission;
  const livrable = donnees.livrable;
  const evaluations = donnees.evaluations || [];
  const derniere = evaluations.length ? evaluations[evaluations.length - 1] : null;

  conteneur.append(el("p", { classe: "meta", texte: "Créée le " + dateCourte(mission.cree_le) + " · producteur #" + mission.producteur_id }));

  if (livrable) {
    conteneur.append(el("h3", { texte: "Livrable v" + livrable.version }),
      el("pre", { classe: "livrable", texte: livrable.contenu }));
  } else {
    conteneur.append(el("p", { classe: "aide", texte: "Aucun livrable pour l'instant." }));
  }

  if (derniere) {
    conteneur.append(el("h3", { texte: "Dernière évaluation" }),
      el("p", {}, pastille(derniere.statut)));
    if (derniere.manques && derniere.manques.length) {
      const liste = el("ul", { classe: "manques" });
      for (const manque of derniere.manques) {
        liste.append(el("li", { classe: manque.type }, manque.critere || "", el("span", { texte: manque.observation || "" })));
      }
      conteneur.append(liste);
    }
    if (derniere.rapport && derniere.rapport.coherence) {
      conteneur.append(el("p", { classe: "aide", texte: derniere.rapport.coherence }));
    }
  }
}

async function changerStatut(tacheId, statut) {
  try {
    await api("/tasks/" + tacheId + "/status", { methode: "POST", corps: { statut: statut } });
    bandeau("Tâche #" + tacheId + " → " + (LIBELLES[statut] || statut) + ".", "ok");
    await ouvrirProjet(etat.projet.projet.id);
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 10000);
  }
}

async function creerMission(tacheId, producteur) {
  try {
    const resultat = await api("/missions", { methode: "POST", corps: { tache_id: tacheId, producteur: producteur } });
    bandeau("Mission #" + resultat.mission.id + " créée.", "ok");
    await ouvrirProjet(etat.projet.projet.id);
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 10000);
  }
}

async function corriger(missionId) {
  try {
    await api("/missions/" + missionId + "/correct", { methode: "POST", corps: {} });
    bandeau("Correction préparée à partir des écarts.", "ok");
    await ouvrirProjet(etat.projet.projet.id);
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 10000);
  }
}

async function lancerJob(chemin, corps, libelle) {
  try {
    const resultat = await api(chemin, {
      methode: "POST",
      corps: corps,
      entetes: { "Idempotency-Key": nouvelleCle() },
    });
    bandeau(libelle + " mis en file (job #" + resultat.job.id + ").", "info", 4000);
    suivreJob(resultat.job.id);
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 10000);
  }
}

async function suivreJob(id) {
  const debut = Date.now();
  while (Date.now() - debut < 11 * 60 * 1000) {
    await new Promise((resoudre) => setTimeout(resoudre, 2000));
    let job;
    try {
      job = (await api("/jobs/" + id)).job;
    } catch (erreur) {
      bandeau(erreur.message, "erreur", 8000);
      return;
    }
    if (job.statut === "termine") {
      bandeau("Travail terminé. " + ((job.resultat && job.resultat.message) || ""), "ok", 7000);
      await rafraichir();
      return;
    }
    if (job.statut === "echec") {
      bandeau("Échec : " + (job.erreur || "raison inconnue"), "erreur", 14000);
      await rafraichir();
      return;
    }
  }
  bandeau("Travail toujours en cours : reviens plus tard.", "info", 8000);
}

async function rafraichir() {
  try {
    if (etat.vue === "projet" && etat.projet) {
      await ouvrirProjet(etat.projet.projet.id);
    } else if (etat.vue === "file") {
      await chargerFile();
      rendreFile();
    }
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 8000);
  }
}

function carteAutorisations(projet) {
  const autorisations = (projet.autorisations || []).filter((a) => a.decision === "en_attente");
  const permanentes = (projet.autorisations_permanentes || []).filter((g) => !g.revoque_le);
  const carte = el("article", { classe: "carte" }, el("h2", { texte: "Autorisations" }));

  if (!autorisations.length && !permanentes.length) {
    carte.append(el("p", { classe: "aide", texte: "Aucune autorisation en attente." }));
    return carte;
  }
  for (const autorisation of autorisations) {
    carte.append(el("p", {},
      el("span", { classe: "pastille attente", texte: "en attente" }), " " + autorisation.action,
      el("span", { classe: "aide", texte: " — à décider sur le serveur (commander auth-decide " + autorisation.id + ")" })));
  }
  for (const permanente of permanentes) {
    carte.append(el("p", {},
      el("span", { classe: "pastille", texte: "permanente" }), " " + permanente.categorie +
        " · " + permanente.utilisations + "/" + (permanente.max_utilisations === null ? "∞" : permanente.max_utilisations),
      el("button", { type: "button", classe: "lien", texte: "révoquer",
        onclick: () => revoquer(permanente.id) })));
  }
  return carte;
}

async function revoquer(id) {
  if (!window.confirm("Révoquer cette autorisation permanente ? L'API peut restreindre, jamais desserrer.")) return;
  try {
    await api("/grants/" + id + "/revoke", { methode: "POST", corps: {} });
    bandeau("Autorisation permanente révoquée.", "ok");
    await ouvrirProjet(etat.projet.projet.id);
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 10000);
  }
}

function carteCouts(couts) {
  const carte = el("article", { classe: "carte" }, el("h2", { texte: "Coûts" }));
  if (!couts) {
    carte.append(el("p", { classe: "aide", texte: "Indisponible." }));
    return carte;
  }
  carte.append(el("p", { classe: "meta", texte: "Dépensé " + montant(couts.depense) + " · budget " + montant(couts.budget) }));
  const lignes = couts.par_producteur || [];
  if (!lignes.length) {
    carte.append(el("p", { classe: "aide", texte: "Aucun appel facturé." }));
    return carte;
  }
  for (const ligne of lignes) {
    carte.append(el("p", { classe: "meta", texte: ligne.producteur + " : " + ligne.appels + " appel(s), coût " +
      montant(ligne.cout) + (ligne.estimes ? " (" + ligne.estimes + " estimé(s))" : "") }));
  }
  return carte;
}

function carteJournal(journal) {
  const details = el("details", { classe: "carte" }, el("summary", { texte: "Journal" }));
  if (!journal) {
    details.append(el("p", { classe: "aide", texte: "Indisponible." }));
    return details;
  }
  const liste = el("ul", { classe: "journal" });
  for (const evenement of (journal.evenements || []).slice().reverse()) {
    liste.append(el("li", {},
      el("time", { texte: dateCourte(evenement.date) }),
      el("strong", { texte: evenement.type + " " }),
      evenement.detail || ""));
  }
  details.append(liste);
  return details;
}

/* ---------- modeles ----------
   Choisir un modele est de la configuration : l'API l'accepte, le journalise, et renvoie le
   prix pour qu'il soit visible. Rien ici ne change de fournisseur ni ne desserre une regle :
   le fournisseur par defaut reste celui de .env, et la regle du cout inconnu s'applique. */

const PORTEES = {
  tache: "choix de la tâche",
  projet: "choix du projet",
  choix: "choix global",
  defaut: "fournisseur par défaut (.env)",
};

function prixModele(modele) {
  if (modele && modele.gratuit) return "gratuit";
  if (!modele || !modele.prix_connu) return "coût inconnu";
  return montant(modele.prix_entree) + " / " + montant(modele.prix_sortie) + " par million";
}

function outilsModele(modele) {
  if (modele.outils === true) return "oui";
  if (modele.outils === false) return "non";
  return "inconnu";
}

async function ouvrirModeles(projetId) {
  const donnees = await api("/projects");
  etat.projets = donnees.projets || [];
  if (projetId !== undefined) etat.modeleProjet = projetId;
  if (!etat.modeleProjet && etat.projets.length) etat.modeleProjet = etat.projets[0].id;
  if (etat.modeleProjet) {
    const projet = await api("/projects/" + etat.modeleProjet);
    etat.tachesModeles = projet.taches || [];
  } else {
    etat.tachesModeles = [];
    etat.modeleTache = null;
  }
  await chargerModeles();
  rendreModeles();
}

async function chargerModeles() {
  let requete = "";
  if (etat.modeleTache) requete = "?tache_id=" + etat.modeleTache;
  else if (etat.modeleProjet) requete = "?projet_id=" + etat.modeleProjet;
  etat.modeles = await api("/models" + requete);
}

function rendreModeles() {
  const zone = $("#vue-modeles");
  zone.replaceChildren();
  const donnees = etat.modeles;
  if (!donnees) {
    zone.append(el("p", { classe: "aide", texte: "Indisponible." }));
    return;
  }
  const effectif = donnees.effectif || {};
  zone.append(el("article", { classe: "carte" },
    el("h2", { texte: "Modèle effectif" }),
    el("p", { classe: "meta", texte: (effectif.modele || "?") + " · " + (effectif.fournisseur || "?") +
      " · " + (PORTEES[effectif.portee] || effectif.portee || "?") }),
    el("p", { classe: "meta", texte: "Prix : " + prixModele(effectif) }),
    el("p", { classe: "aide", texte: "Choisir un modèle change la base de prix. Le choix est journalisé, et la règle du coût inconnu reste la même : rien ne part sur un coût inconnu sans ton accord." })));

  if (!etat.projets.length) {
    zone.append(el("article", { classe: "carte" },
      el("p", { classe: "aide", texte: "Aucun projet : crée-en un depuis le serveur pour choisir un modèle." })));
    return;
  }

  const choixProjet = el("select", { "aria-label": "Projet" });
  for (const projet of etat.projets) {
    choixProjet.append(el("option", { value: String(projet.id), selected: projet.id === etat.modeleProjet }, projet.nom));
  }
  choixProjet.addEventListener("change", () => {
    etat.modeleTache = null;
    ouvrirModeles(Number(choixProjet.value)).catch((erreur) => bandeau(erreur.message, "erreur"));
  });

  const choixTache = el("select", { "aria-label": "Tâche" });
  choixTache.append(el("option", { value: "" }, "Projet entier"));
  for (const tache of etat.tachesModeles) {
    choixTache.append(el("option", { value: String(tache.id), selected: tache.id === etat.modeleTache },
      "#" + tache.id + " " + tache.titre));
  }
  choixTache.addEventListener("change", () => {
    etat.modeleTache = choixTache.value ? Number(choixTache.value) : null;
    chargerModeles().then(rendreModeles).catch((erreur) => bandeau(erreur.message, "erreur"));
  });

  zone.append(el("article", { classe: "carte" },
    el("h2", { texte: "Cible du choix" }),
    el("div", { classe: "actions" }, choixProjet, choixTache),
    el("div", { classe: "actions" },
      el("button", { type: "button", texte: "Retirer le choix", onclick: () => retirerModele() }))));

  const carte = el("article", { classe: "carte" }, el("h2", { texte: "Modèles" }));
  const lignes = (donnees.modeles || []).concat(donnees.enregistres || []);
  if (!lignes.length) carte.append(el("p", { classe: "aide", texte: "Catalogue vide." }));
  for (const modele of lignes) carte.append(ligneModele(modele));
  zone.append(carte);
}

function ligneModele(modele) {
  const marques = [];
  if (modele.defaut) marques.push("défaut");
  if (modele.choisi) marques.push("choisi");
  if (modele.source === "enregistre") marques.push("enregistré à la main");
  return el("div", { classe: "ligne" },
    el("div", {},
      el("p", {}, el("strong", { texte: modele.id }), marques.length ? " (" + marques.join(", ") + ")" : ""),
      el("p", { classe: "meta", texte: "Prix : " + prixModele(modele) + " · outils : " + outilsModele(modele) })),
    el("button", { type: "button", texte: "Choisir", onclick: () => choisirModele(modele.id) }));
}

function cheminModele() {
  if (etat.modeleTache) return "/tasks/" + etat.modeleTache + "/model";
  if (etat.modeleProjet) return "/projects/" + etat.modeleProjet + "/model";
  return null;
}

async function choisirModele(id) {
  const chemin = cheminModele();
  if (!chemin) {
    bandeau("Choisis d'abord un projet.", "erreur", 8000);
    return;
  }
  try {
    const reponse = await api(chemin, { methode: "POST", corps: { modele: id } });
    bandeau("Modèle choisi : " + reponse.choix.id + " (" + prixModele(reponse.choix) + ").", "ok", 8000);
    await chargerModeles();
    rendreModeles();
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 10000);
  }
}

async function retirerModele() {
  const chemin = cheminModele();
  if (!chemin) {
    bandeau("Choisis d'abord un projet.", "erreur", 8000);
    return;
  }
  try {
    await api(chemin, { methode: "POST", corps: { modele: null } });
    bandeau("Choix retiré : retour au choix suivant, puis au fournisseur par défaut.", "ok", 8000);
    await chargerModeles();
    rendreModeles();
  } catch (erreur) {
    bandeau(erreur.message, "erreur", 10000);
  }
}

/* ---------- reglages ---------- */

async function ouvrirReglages() {
  etat.sante = await api("/health");
  rendreReglages();
}

function rendreReglages() {
  const zone = $("#vue-reglages");
  zone.replaceChildren();
  const sante = etat.sante || {};
  const masque = etat.jeton ? etat.jeton.slice(0, 10) + "…" : "aucun";

  zone.append(el("article", { classe: "carte" },
    el("h2", { texte: "État du serveur" }),
    el("p", { classe: "meta", texte: "Version " + (sante.version || "?") + " · service " + (sante.service || "?") }),
    el("p", {}, sante.arret_urgence ? el("span", { classe: "pastille ko", texte: "arrêt d'urgence actif" }) : el("span", { classe: "pastille ok", texte: "en marche" })),
    el("p", { classe: "meta", texte: (sante.jobs_actifs || 0) + " travail(x) en cours · " + (sante.exposition || "") })));

  const boutonArret = el("button", { type: "button", classe: "danger", texte: "Arrêt d'urgence",
    onclick: async () => {
      if (!window.confirm("Arrêter toutes les missions ? La reprise se fait uniquement sur le serveur.")) return;
      try {
        await api("/stop", { methode: "POST", corps: {} });
        bandeau("Arrêt d'urgence actif.", "ok");
        await ouvrirReglages();
      } catch (erreur) {
        bandeau(erreur.message, "erreur", 10000);
      }
    } });
  zone.append(el("article", { classe: "carte" },
    el("h2", { texte: "Arrêt d'urgence" }),
    el("p", { classe: "aide", texte: "Coupe l'envoi des missions et l'exécution de commandes. L'API peut arrêter ; elle ne peut pas relancer." }),
    boutonArret));

  zone.append(el("article", { classe: "carte" },
    el("h2", { texte: "Jeton" }),
    el("p", { classe: "meta", texte: "Jeton enregistré : " + masque }),
    el("p", { classe: "aide", texte: "Il reste dans ce navigateur. Révoque-le sur le serveur (token-revoke) en cas de perte du téléphone." }),
    el("button", { type: "button", texte: "Se déconnecter", onclick: () => deconnecter("Déconnecté.") })));

  zone.append(el("article", { classe: "carte" },
    el("h2", { texte: "Installer sur l'écran d'accueil" }),
    el("p", { classe: "aide", texte: "Chrome sur Android : menu (les trois points en haut à droite) puis « Ajouter à l'écran d'accueil ». La page s'ouvre ensuite en plein écran, sans barre d'adresse." })));
}

/* ---------- demarrage ---------- */

async function initialiser() {
  $("#form-connexion").addEventListener("submit", async (evenement) => {
    evenement.preventDefault();
    const champ = $("#jeton");
    const erreur = $("#erreur-connexion");
    erreur.hidden = true;
    try {
      await connecter(champ.value);
      champ.value = "";
    } catch (probleme) {
      erreur.textContent = probleme.message;
      erreur.hidden = false;
    }
  });

  for (const bouton of document.querySelectorAll("#nav button")) {
    bouton.addEventListener("click", () => allerA(bouton.dataset.vue));
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  if (etat.jeton) {
    try {
      await demarrerSession();
    } catch (erreur) {
      deconnecter("Session expirée : reconnecte-toi.");
    }
  } else {
    afficherVue("connexion");
  }
}

document.addEventListener("DOMContentLoaded", initialiser);
