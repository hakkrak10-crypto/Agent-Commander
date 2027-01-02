"""Mode conversation : langue de l'utilisateur, propositions confirmees, verbes reserves refuses."""
import json
import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.errors import ChatError
from ai_commander.core.models import AuthDecision, MissionStatus, TaskStatus
from ai_commander.integrations.llm import FakeLLM
from ai_commander.intelligence.chat import (
    FORBIDDEN_ACTIONS, ChatEngine, parse_reply, render_reply, validate_action,
)
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine
from ai_commander.producers.registry import ProducerRegistry


def tour(reponse: str = "", langue: str = "fr", action=None, resume: str = "") -> str:
    return json.dumps({"langue": langue, "reponse": reponse, "action": action, "resume": resume},
                      ensure_ascii=False)


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.registry = ProducerRegistry(self.store, llm_factory=lambda: FakeLLM(["livrable"]))
        self.engine = MissionEngine(self.cmd, self.registry)
        self.p = self.cmd.create_project("App", "Une application")

    def tearDown(self):
        self.store.close()

    def chat(self, *reponses: str) -> ChatEngine:
        return ChatEngine(self.cmd, self.engine, FakeLLM(list(reponses)))

    def events(self, kind: str) -> list[dict]:
        return [e for e in self.store.list_events(self.p.id) if e["kind"] == kind]

    # ---- langue
    def test_repond_dans_la_langue_de_l_utilisateur(self):
        llm = FakeLLM([tour("حسنا، سأساعدك في ذلك.", langue="ar")])
        chat = ChatEngine(self.cmd, self.engine, llm)
        reply = chat.send(self.p.id, "أريد إنشاء مهمة")
        self.assertEqual(reply.text, "حسنا، سأساعدك في ذلك.")
        self.assertEqual(reply.language, "ar")
        self.assertEqual(self.store.get_chat_session(reply.session_id).language, "ar")
        system, prompt = llm.calls[0]
        self.assertIn("dans SA langue", system)
        self.assertIn("أريد إنشاء مهمة", prompt)

    def test_la_langue_de_la_conversation_revient_dans_le_contexte(self):
        llm = FakeLLM([tour("Bonjour", langue="fr"), tour("Merci", langue="fr")])
        chat = ChatEngine(self.cmd, self.engine, llm)
        first = chat.send(self.p.id, "Bonjour")
        chat.send(self.p.id, "Merci", session_id=first.session_id)
        self.assertIn("langue de la conversation : fr", llm.calls[1][1])
        self.assertIn("UTILISATEUR : Bonjour", llm.calls[1][1])

    # ---- propositions
    def test_la_conversation_cree_la_mission_apres_confirmation(self):
        task = self.cmd.add_task(self.p.id, "Rediger", "contient: alpha")
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        self.registry.register("sim", "simulated", ["redaction"], est_cost=0.5)
        chat = self.chat(tour("Je peux creer la mission.",
                              action={"type": "creer_mission", "tache": task.id, "producteur": "sim"},
                              resume="creer la mission de la tache #1"))
        reply = chat.send(self.p.id, "cree la mission pour la tache 1")
        self.assertIsNotNone(reply.action)
        self.assertEqual(reply.action.type, "creer_mission")
        self.assertEqual(self.store.list_missions(self.p.id), [])  # rien sans confirmation

        result = chat.confirm(reply.session_id)
        self.assertEqual(result["type"], "creer_mission")
        missions = self.store.list_missions(self.p.id)
        self.assertEqual(len(missions), 1)
        self.assertEqual(missions[0].status, MissionStatus.PRETE)  # creee, pas envoyee
        self.assertEqual(self.cmd.total_spent(self.p.id), 0.0)     # aucun cout engage
        self.assertIsNone(chat.pending_action(reply.session_id))

    def test_le_plan_propose_reste_en_attente(self):
        plan = {"strategie": "s", "risques": [], "taches": [{"titre": "t", "criteres": [], "depend_de": []}]}
        chat = self.chat(tour("Je prepare un plan.", action={"type": "proposer_plan"}),
                         json.dumps(plan))
        reply = chat.send(self.p.id, "propose un plan")
        self.assertEqual(self.store.list_tasks(self.p.id), [])
        chat.confirm(reply.session_id)
        self.assertIsNotNone(self.store.get_setting(f"plan:{self.p.id}"))
        self.assertEqual(self.store.list_tasks(self.p.id), [])  # toujours aucune tache creee

    def test_demander_une_autorisation_ne_la_decide_pas(self):
        chat = self.chat(tour("Je demande l'autorisation.",
                              action={"type": "demander_autorisation", "action": "envoyer_mission:sim"}))
        reply = chat.send(self.p.id, "demande l'autorisation d'envoyer")
        chat.confirm(reply.session_id)
        auths = self.store.list_authorizations(self.p.id)
        self.assertEqual(len(auths), 1)
        self.assertEqual(auths[0].decision, AuthDecision.EN_ATTENTE)

    def test_arreter_reste_une_proposition(self):
        chat = self.chat(tour("Je peux arreter.", action={"type": "arreter"}))
        reply = chat.send(self.p.id, "arrete tout")
        self.assertFalse(self.cmd.is_stopped())
        chat.confirm(reply.session_id)
        self.assertTrue(self.cmd.is_stopped())

    def test_annuler_jette_la_proposition(self):
        chat = self.chat(tour("Objectif ?", action={"type": "ajouter_objectif", "text": "Un ecran"}))
        reply = chat.send(self.p.id, "ajoute un objectif")
        chat.cancel(reply.session_id)
        self.assertIsNone(chat.pending_action(reply.session_id))
        self.assertEqual(self.store.list_objectives(self.p.id), [])
        self.assertTrue(self.events("chat_proposition_jete"))

    def test_confirm_sans_proposition_echoue(self):
        chat = self.chat(tour("Bonjour"))
        reply = chat.send(self.p.id, "salut")
        with self.assertRaises(ChatError):
            chat.confirm(reply.session_id)

    # ---- verbes reserves
    def test_les_verbes_reserves_sont_refuses(self):
        for kind in FORBIDDEN_ACTIONS:
            with self.subTest(kind=kind):
                chat = self.chat(tour("Je ne peux pas.", action={"type": kind, "tache": 1}))
                reply = chat.send(self.p.id, "fais-le")
                self.assertIsNone(reply.action)
                self.assertTrue(reply.warnings)
                self.assertIsNone(chat.pending_action(reply.session_id))
                self.assertTrue(self.events("chat_action_refusee"))

    def test_aucune_regle_ne_bouge_apres_une_conversation(self):
        task = self.cmd.add_task(self.p.id, "T", "")
        chat = self.chat(
            tour("ok", action={"type": "changer_mode", "mode": "autorise"}),
            tour("ok", action={"type": "changer_budget", "montant": 1000}),
            tour("ok", action={"type": "valider_tache", "tache": task.id}),
            tour("ok", action={"type": "lever_arret"}),
        )
        for message in ("passe en mode autorise", "budget 1000", "valide la tache", "leve l'arret"):
            chat.send(self.p.id, message)
        self.assertEqual(self.cmd.get_mode(self.p.id), "assiste")
        self.assertIsNone(self.store.get_project(self.p.id).budget)
        self.assertEqual(self.store.get_task(task.id).status, TaskStatus.A_PREPARER)
        self.assertFalse(self.cmd.is_stopped())

    # ---- robustesse
    def test_une_reponse_non_json_reste_un_texte(self):
        chat = self.chat("Bonjour, comment puis-je aider ?")
        reply = chat.send(self.p.id, "bonjour")
        self.assertEqual(reply.text, "Bonjour, comment puis-je aider ?")
        self.assertIsNone(reply.action)

    def test_message_vide_ou_trop_long(self):
        chat = self.chat(tour("ok"))
        with self.assertRaises(ChatError):
            chat.send(self.p.id, "   ")
        with self.assertRaises(ChatError):
            chat.send(self.p.id, "x" * 3000)

    def test_session_reutilisee_sauf_demande(self):
        chat = self.chat(tour("un"), tour("deux"), tour("trois"))
        first = chat.send(self.p.id, "un")
        second = chat.send(self.p.id, "deux")
        self.assertEqual(first.session_id, second.session_id)
        third = chat.send(self.p.id, "trois", new_session=True)
        self.assertNotEqual(third.session_id, second.session_id)
        self.assertEqual(len(self.store.list_chat_sessions(self.p.id)), 2)

    def test_historique_conserve_les_tours(self):
        chat = self.chat(tour("Salut"))
        reply = chat.send(self.p.id, "bonjour")
        messages = chat.history(reply.session_id)
        self.assertEqual([m.role for m in messages], ["utilisateur", "assistant"])
        self.assertEqual(messages[0].content, "bonjour")
        self.assertEqual(messages[1].content, "Salut")
        self.assertEqual(messages[1].meta["langue"], "fr")

    def test_render_reply_annonce_la_proposition(self):
        chat = self.chat(tour("Je propose.", action={"type": "ajouter_objectif", "text": "Un ecran"},
                              resume="ajouter l'objectif"))
        reply = chat.send(self.p.id, "ajoute un objectif")
        rendered = render_reply(reply)
        self.assertIn("Je propose.", rendered)
        self.assertIn("Proposition en attente : ajouter l'objectif", rendered)
        self.assertIn(f"commander chat-confirm {reply.session_id}", rendered)


class ParseReplyTests(unittest.TestCase):
    def test_json_entoure_de_balises(self):
        text, langue, action, resume = parse_reply(
            '```json\n{"langue": "en", "reponse": "Sure", "action": null, "resume": ""}\n```')
        self.assertEqual((text, langue, action), ("Sure", "en", None))

    def test_action_inconnue_refusee(self):
        action, motif = validate_action({"type": "supprimer_tout"})
        self.assertIsNone(action)
        self.assertIn("inconnue", motif)

    def test_tache_sans_titre_refusee(self):
        action, motif = validate_action({"type": "ajouter_tache", "criteres": []})
        self.assertIsNone(action)
        self.assertIn("titre", motif)


if __name__ == "__main__":
    unittest.main()
