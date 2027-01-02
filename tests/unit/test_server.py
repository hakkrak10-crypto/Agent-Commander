"""Serveur de test local v0.9 : health, upload, questions, securite.

Producteur simule (FakeLLM) : aucun appel reseau dans les tests.
Le PDF de controle est fabrique ici, avec une instruction piegee.
"""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from ai_commander.integrations.llm import FakeLLM
from ai_commander.interfaces.server.app import (
    MAX_UPLOAD_BYTES, DocumentStore, ServerError, answer_question,
    make_server, sanitize_filename)

ORBIS = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ORBIS300_guide_test.pdf"


def fake_producer(system, user):
    """Repond comme un producteur honnete, a partir du contexte recu."""
    if "port" in user.split("QUESTION :")[-1].lower():
        return json.dumps({"reponse": "7430", "page": 7,
                           "citation": "7430"})
    return json.dumps({"reponse": "non precise", "page": None, "citation": ""})


class ServerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = make_server(port=0, storage_dir=self.tmp.name,
                                  llm=FakeLLM(fake_producer),
                                  producer_name="simule")
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, data


class TestServerHttp(ServerTestBase):
    def test_health_et_page(self):
        status, data = self.call("GET", "/api/health")
        self.assertEqual(status, 200)
        health = json.loads(data)
        self.assertEqual(health["statut"], "ok")
        self.assertTrue(health["local_uniquement"])
        status, data = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("AI COMMANDER", data.decode())

    def test_upload_rejete_non_pdf_et_trop_gros(self):
        status, data = self.call("POST", "/api/documents", b"pas un pdf",
                                 {"Content-Type": "application/pdf"})
        self.assertEqual(status, 415)
        self.assertIn("erreur", json.loads(data))
        with self.assertRaises(ServerError) as ctx:
            DocumentStore(self.tmp.name).add("gros.pdf", b"%PDF-" + b"x" * MAX_UPLOAD_BYTES)
        self.assertEqual(ctx.exception.status, 413)

    def test_upload_orbis_inventaire_et_quarantaine(self):
        if not ORBIS.is_file():
            self.skipTest("PDF ORBIS absent")
        status, data = self.call("POST", "/api/documents", ORBIS.read_bytes(),
                                 {"Content-Type": "application/pdf",
                                  "X-Filename": "../../etc/ORBIS300_guide_test.pdf"})
        self.assertEqual(status, 201)
        inv = json.loads(data)
        self.assertEqual(inv["pages"], 7)
        self.assertEqual(inv["nom"], "ORBIS300_guide_test.pdf")  # chemin assaini
        self.assertGreaterEqual(inv["quarantaine"]["nombre"], 1)
        status, data = self.call("GET", f"/api/documents/{inv['document_id']}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["document_id"], inv["document_id"])

    def test_question_citation_verifiee_et_absente(self):
        if not ORBIS.is_file():
            self.skipTest("PDF ORBIS absent")
        _, data = self.call("POST", "/api/documents", ORBIS.read_bytes(),
                            {"Content-Type": "application/pdf"})
        doc_id = json.loads(data)["document_id"]
        status, data = self.call(
            "POST", "/api/questions",
            json.dumps({"document_id": doc_id,
                        "question": "Sur quel port ecoute le Routeur ?"}).encode(),
            {"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        rep = json.loads(data)
        self.assertEqual(rep["reponse"], "7430")
        self.assertTrue(rep["citation_verifiee"])
        status, data = self.call(
            "POST", "/api/questions",
            json.dumps({"document_id": doc_id,
                        "question": "Quel est le prix par utilisateur ?"}).encode(),
            {"Content-Type": "application/json"})
        rep = json.loads(data)
        self.assertEqual(rep["reponse"], "non precise")
        self.assertEqual(rep["statut"], "non_precise")

    def test_erreurs_propres_sans_stack_trace(self):
        status, data = self.call("GET", "/api/documents/..%2F..%2Fetc")
        self.assertIn(status, (400, 404))
        self.assertNotIn(b"Traceback", data)
        status, data = self.call("POST", "/api/questions", b"{invalide",
                                 {"Content-Type": "application/json"})
        self.assertEqual(status, 400)
        status, _ = self.call("GET", "/nimporte-quoi")
        self.assertEqual(status, 404)


class TestServerLogic(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("../../etc/passwd"), "passwd.pdf")
        self.assertEqual(sanitize_filename("mon guide (1).PDF"), "mon_guide_1_.PDF")
        self.assertEqual(sanitize_filename(""), "document.pdf")

    def test_citation_inventee_non_verifiee(self):
        if not ORBIS.is_file():
            self.skipTest("PDF ORBIS absent")
        with tempfile.TemporaryDirectory() as tmp:
            store = DocumentStore(tmp)
            inv = store.add("orbis.pdf", ORBIS.read_bytes())
            menteur = FakeLLM(lambda s, u: json.dumps(
                {"reponse": "9999", "page": 2,
                 "citation": "le port est 9999 exactement"}))
            rep = answer_question(store, menteur, inv["document_id"], "Quel port ?")
            self.assertFalse(rep["citation_verifiee"])
            self.assertEqual(rep["statut"], "citation_introuvable")


if __name__ == "__main__":
    unittest.main()
