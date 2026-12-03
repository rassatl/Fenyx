"""
Démonstration de « Mes factures » et de l'« Espace expert » avec des données fictives.

Utilise les vrais programmes du dossier parent, mais :
  - les données sont dans « Démo vidéo\\données » (vidées à chaque départ), jamais dans les vrais dossiers du Bureau ;
  - Gmail est remplacé par une fausse boîte (aucune connexion, aucun mot de passe) et aucun e-mail ne part ;
  - les adresses sont différentes (8770 et 8790) : les vrais outils peuvent rester ouverts.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import os
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path[:0] = [str(ICI), str(ICI.parent)]
import compte  # noqa: E402
import donnees_fictives as fictif  # noqa: E402
import expert  # noqa: E402
import ia_documents  # noqa: E402
import tableau_de_bord as tdb  # noqa: E402
import telecharger_factures as gmail  # noqa: E402

PORT_SINISTRE, PORT_EXPERT = 8770, 8790
DONNEES, A_DEPOSER = ICI / "données", ICI / "À déposer"
INVENTAIRE, PHOTO = A_DEPOSER / "Inventaire Inès M.pdf", A_DEPOSER / "Photo du bureau brûlé.jpg"
BADGE = ('<div style="position:fixed;right:24px;bottom:12px;z-index:9999;pointer-events:none;background:#10264d;color:#fff;'
         'font:600 13px/1 Segoe UI,sans-serif;padding:8px 12px;border-radius:8px;opacity:.85">Démonstration : données fictives</div>'
         '<script>try{localStorage.setItem("mesfactures.bienvenue","true")}catch{}</script></body>')
SCENES = {"2": "l'expert crée le dossier", "3": "le sinistré se connecte", "4": "les factures et la photo",
          "5": "le sinistré envoie son dossier", "6": "l'expert vérifie et répond", "7": "l'expert génère le rapport"}


# --- rien ne sort de la démonstration : ni Gmail, ni e-mail, ni Corbeille
# Seule exception : le rapport de la scène 7, rédigé par Gemini quand on clique (données fictives)
CLE_GEMINI = os.environ.pop("GEMINI_API_KEY", "").strip()


def supprimer(p: Path) -> bool:
    shutil.rmtree(p) if p.is_dir() else p.unlink()
    return True


gmail.imaplib = type("FauxImaplib", (), {"IMAP4_SSL": fictif.FausseBoite, "IMAP4": gmail.imaplib.IMAP4})
tdb.TableauDeBord.envoyer_smtp = lambda *a: time.sleep(1)
tdb.vers_corbeille = expert.vers_corbeille = supprimer
_envoyer = tdb._Gestionnaire._envoyer_octets


def envoyer_avec_badge(self, code, corps, type_contenu, entetes=None):
    if type_contenu.startswith("text/html"):
        debut, balise, suite = corps.rpartition(b"</body>")
        corps = debut + BADGE.encode() + suite if balise else corps + BADGE.encode()
    return _envoyer(self, code, corps, type_contenu, entetes)


tdb._Gestionnaire._envoyer_octets = envoyer_avec_badge


class Demo:
    def __init__(self):
        self.s = tdb.TableauDeBord(DONNEES / "factures", "", ICI / "demo.py", synchroniser=gmail.synchroniser,
                                   compte=compte.Compte(DONNEES / "factures", DONNEES / "compte.json", dossier_impose=True))
        self.s.ports_expert = (PORT_EXPERT,)  # jamais le vrai espace expert
        self.s.port = PORT_SINISTRE
        self.s._serveur = tdb._Serveur(("127.0.0.1", PORT_SINISTRE), type("G", (tdb._Gestionnaire,), {"tdb": self.s}))  # échoue si déjà ouvert
        self.vider()
        fictif.pieces_a_deposer(A_DEPOSER)
        self.e = expert.EspaceExpert(DONNEES / "expert", CLE_GEMINI)
        threading.Thread(target=self.s._serveur.serve_forever, daemon=True).start()
        threading.Thread(target=lambda: self.e.lancer(False, (PORT_EXPERT,)), daemon=True).start()
        self.url_s, self.url_e = f"http://127.0.0.1:{PORT_SINISTRE}/", f"http://127.0.0.1:{PORT_EXPERT}/"
        limite = time.monotonic() + 10
        while not self.e.port:
            if time.monotonic() > limite:
                raise OSError("port de l'expert occupé")
            time.sleep(0.05)

    @staticmethod
    def vider() -> None:
        for nom in ("expert", "factures"):
            dossier = DONNEES / nom
            dossier.mkdir(parents=True, exist_ok=True)
            for x in list(dossier.iterdir()):
                for _ in range(15):
                    try:
                        supprimer(x)
                        break
                    except OSError:
                        time.sleep(0.2)
                else:
                    raise RuntimeError(f"Impossible de vider « {x.name} » : fermez les documents ouverts, puis réessayez.")

    def preparer(self, scene: str) -> str:
        """Remet les deux outils dans l'état du début de la scène ; renvoie la page à filmer."""
        n = int(scene)
        with self.e._verrou, self.s._verrou:
            self.s.compte.oublier()
            self.s.adresse, self.s.mot_de_passe = "", "demonstration"
            self.vider()
            self.s._synchro = {"en_cours": False}
            self.s._journal.clear()
            self.e.exemples({"ajouter": True})
            if n >= 3:
                ident = self.e.importer(INVENTAIRE.read_bytes(), INVENTAIRE.name, "nouveau", infos={
                    "email": fictif.ADRESSE, "numero": "DEMO-2026-01", "assureur": "Assurance Exemple",
                    "date_sinistre": fictif.INCENDIE.isoformat()})["id"]
        if n == 2:
            return self.url_e
        if n == 3:
            return self.url_s
        self.verifier(self.s.connecter({"adresse": fictif.ADRESSE}))
        if not self.s.etat_expert()["relie"]:
            raise RuntimeError("Le dossier de l'expert n'a pas été trouvé. Retapez le numéro de la scène.")
        if n >= 5:
            self.remplir()
        if n < 6:
            return self.url_s + ("#dossier" if n == 5 else "")
        self.verifier(self.s.vers_expert("dossier"))
        if n == 7:
            self.completer(ident)
        return f"{self.url_e}#/{ident}"

    def completer(self, ident: str) -> None:
        """Fin du dossier : le bon RIB est arrivé, les dernières pièces aussi, et l'expert a tout validé.
        La photo marquée « créé par une IA » (facultative) est retirée du dossier."""
        with self.e._verrou:
            chemin, d = self.e._trouver(ident)
            for p in d["pieces"]:
                if p["code"] in ("rib", "photos_avant"):
                    p["fichiers"].clear()
            self.e._ecrire(chemin, d)
            self.e.piece({"id": ident, "code": "photos_avant", "statut": "manquante"})
            for code, nom, pdf in [("rib", "RIB.pdf", (A_DEPOSER / "RIB.pdf").read_bytes()), *fictif.pieces_finales()]:
                self.e.joindre(pdf, nom, ident, code)
            for p in self.e._trouver(ident)[1]["pieces"]:
                if p["statut"] == "recue":
                    self.e.piece({"id": ident, "code": p["code"], "statut": "validee"})

    def remplir(self) -> None:
        """Fin de la scène 4 : factures récupérées et reliées, photo et pièces ajoutées."""
        pause, fictif.FausseBoite.pause = fictif.FausseBoite.pause, 0
        try:
            gmail.synchroniser(self.s.adresse, "x", self.s.racine, dt.date.today() - dt.timedelta(days=730), journal=lambda *_: None)
        finally:
            fictif.FausseBoite.pause = pause
        d = self.s.donnees()
        fichiers = {f["chemin"]: f for r in d["arbre"]["enfants"] if r["type"] == "dossier" for f in r["enfants"]}
        noms = {b["id"]: b["libelle"] for b in d["inventaire"]["biens"]}
        elements: dict[str, dict] = {}
        for p in d["inventaire"]["propositions"]:
            f = fichiers[p["chemin"]]
            el = elements.setdefault(p["chemin"], {"chemin": p["chemin"], "objet": noms[p["bien"]], "type": "facture", "biens": [],
                                                   "depuis_inventaire": True, "montant": f.get("montant"), "date_achat": f["date"]})
            el["biens"].append(p["bien"])
        self.s.enregistrer_dossier({"dossier": {**self.s.lire_dossier(), "elements": list(elements.values())}})
        self.verifier(self.s.ajouter_document(PHOTO.read_bytes(), PHOTO.name))
        dossier = self.s.lire_dossier()
        dossier["elements"][-1]["objet"] = "Bureau et ordinateur brûlés"
        self.s.enregistrer_dossier({"dossier": dossier})
        for code, nom in (("declaration", "Déclaration de sinistre.pdf"), ("identite", "Photo carte d'identité.jpg"), ("rib", "Scan banque.pdf"),
                          ("photos_avant", "Bureau avant l'incendie.jpg")):
            self.verifier(self.s.vers_expert("piece", (A_DEPOSER / nom).read_bytes(), nom, code))

    @staticmethod
    def verifier(reponse: tuple[int, dict]) -> None:
        if reponse[0] != 200:
            raise RuntimeError(reponse[1].get("erreur"))


def main() -> None:
    try:
        demo = Demo()
    except OSError:
        sys.exit("La démonstration est déjà ouverte : utilisez l'autre fenêtre, ou fermez-la avant de relancer.")
    if not ia_documents.ocr_disponible():
        print("\n  Attention : Tesseract n'est pas installé (voir le README). La photo et le scan de la scène 6 ne seront pas reconnus.")
    scene = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in SCENES else "2"
    ouvrir = "--sans-navigateur" not in sys.argv
    while scene != "q":
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                page = demo.preparer(scene)
        except RuntimeError as e:
            print(f"\n  {e}")
        else:
            print(f"\n  Prêt pour la scène {scene} : {SCENES[scene]}\n  Page à filmer : {page}", flush=True)
            if ouvrir:
                webbrowser.open(page)
        print(f"\n  Mes factures  : {demo.url_s}\n  Espace expert : {demo.url_e}\n\n  Pour revenir au début d'une scène, tapez son numéro puis Entrée :")
        for k, v in SCENES.items():
            print(f"    {k}  {v}")
        print("    q  quitter", flush=True)
        scene = ""
        while scene != "q" and scene not in SCENES:
            try:
                scene = input("  > ").strip().lower()
            except EOFError:  # lancée sans clavier
                threading.Event().wait()


if __name__ == "__main__":
    main()
