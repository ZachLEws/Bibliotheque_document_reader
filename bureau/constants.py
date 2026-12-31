"""Application constants and stable UI identifiers."""
# Path from repository root: bureau/constants.py
import sys

from ._qt import QSize, Qt
from .i18n import tr

MAC = sys.platform == "darwin"

CMD = "⌘" if MAC else "Ctrl+"

SETTINGS = [
    ("Apparence", "theme", tr("Thème"), "system", "theme"),
    ("Apparence", "light_scheme", tr("Schéma quand l’ordinateur est clair"), "Clair", "scheme"),
    ("Apparence", "dark_scheme", tr("Schéma quand l’ordinateur est sombre"), "Sombre", "scheme"),
    ("Apparence", "schemes", tr("Couleurs (communes à tous les espaces)"), {}, "editor"),
    ("Apparence", "font", tr("Police"), "", "font"),
    ("Apparence", "text", tr("Taille du texte (0 = système)"), 0, (0, 24)),
    ("Apparence", "size", tr("Taille des vignettes"), 165, (100, 300)),
    ("Apparence", "titles", tr("Titres sous les vignettes"), True, bool),
    ("Apparence", "lines", tr("Lignes par titre"), 2, (1, 3)),
    ("Apparence", "bold", tr("Catégories en gras"), True, bool),
    ("Apparence", "dots", tr("Afficher les matières sur les vignettes"), True, bool),
    ("Barre d’outils", "buttons", tr("Boutons (cocher et glisser)"),
     ["panel", "addpdf", "newfile", "newgroup", "clear", "expand", "collapse", "print", "export", "plist", "planner", "importzip", "backup",
      "restore", "dark", "settings", "size"], "buttons"),
    ("Catégories", "categories", tr("Catégories et matières"), {}, "categories"),
    ("Raccourcis", "shortcuts", tr("Raccourcis"), {}, "shortcuts"),
    ("Démarrage", "restore_search", tr("Rouvrir la dernière recherche et les filtres"), True, bool),
    ("Démarrage", "sections", tr("Catégories à l’ouverture"), "restore",
     [(tr("Comme à la fermeture"), "restore"), (tr("Toutes fermées"), "closed"), (tr("Toutes ouvertes"), "open")]),
    ("Ouverture", "open", tr("Ouvrir les documents"), "app", [(tr("Dans l’application"), "app"), (tr("Lecteur PDF de l’ordinateur"), "external")]),
    ("Ouverture", "ask_app", tr("Demander l’application au premier fichier d’un format"), True, bool),
    ("Ouverture", "app_routes", tr("Applications par format"), {}, "apps"),
    ("Ouverture", "print_dialog", tr("Fenêtre d’impression"), "app" if sys.platform == "win32" else "system",
     [(tr("De l’application"), "app"), (tr("Du système"), "system")]),
    ("Impression", "students", tr("Nombre d’élèves"), 1, (1, 99)),
    ("Impression", "copies_exercises", tr("Copies par défaut : Exercices"), "students",
     [(tr("Nombre d’élèves"), "students"), (tr("1 exemplaire"), "one")]),
    ("Impression", "copies_answers", tr("Copies par défaut : Corrigé"), "one",
     [(tr("Nombre d’élèves"), "students"), (tr("1 exemplaire"), "one")]),
    ("Impression", "copies_all", tr("Copies par défaut : Tout"), "one",
     [(tr("Nombre d’élèves"), "students"), (tr("1 exemplaire"), "one")]),
    ("Recherche", "content", tr("Chercher dans les documents"), True, bool),
    ("Recherche", "typos", tr("Tolérer les fautes de frappe"), True, bool),
    ("Recherche", "synonyms", tr("Chercher aussi les synonymes"), True, bool),
    ("Recherche", "best", tr("Afficher « Meilleurs résultats »"), True, bool),
    ("Affichage", "sort", tr("Trier par"), "title", [(tr("Titre"), "title"), (tr("Date d’ajout"), "added"), (tr("Plus ouverts"), "opens")]),
    ("Affichage", "show_fav", tr("Afficher « Favoris »"), True, bool),
    ("Affichage", "show_recent", tr("Afficher « Ouverts récemment »"), True, bool),
    ("Affichage", "recent_count", tr("Nombre de documents récents"), 10, (5, 30)),
    ("Bibliothèque", "library", tr("Dossier (vide = dossier de départ)"), "", "folder"),
    ("Bibliothèque", "scope", tr("Analyser"), "library",
     [(tr("Le dossier de la bibliothèque"), "library"), (tr("+ Documents, Bureau et Téléchargements"), "documents"),
      (tr("+ Les dossiers choisis ci-dessous"), "custom")]),
    ("Bibliothèque", "folders", tr("Dossiers ajoutés"), [], "folders"),
    ("Bibliothèque", "excluded", tr("Dossiers exclus de l’analyse"), [], "excluded"),
    ("Indexation", "ocr", tr("Reconnaître le texte des PDF numérisés et des images (OCR)"), True, bool),
]

BUTTONS = {"panel": tr("Panneau d’aperçu"), "clear": tr("Effacer les filtres"), "expand": tr("Tout déplier"),
           "collapse": tr("Tout replier"), "print": tr("Imprimer la sélection"), "export": tr("Exporter en PDF"),
           "plist": tr("Imprimer une liste"), "planner": tr("Planificateur"), "importzip": tr("Importer une liste (ZIP)"),
           "backup": tr("Sauvegarder mes listes"), "addpdf": tr("Ajouter des fichiers"), "newfile": tr("Nouveau fichier"), "newgroup": tr("Nouveau groupe"), "restore": tr("Restaurer une sauvegarde"), "dark": tr("Mode sombre"),
           "settings": tr("Paramètres"), "size": tr("Taille des vignettes")}

COLORS = {"window": tr("Fond"), "text": tr("Texte"), "buttons": tr("Boutons"), "field": tr("Champ de recherche"),
          "header": tr("En-têtes de catégorie"), "hover": tr("Survol"), "selection": tr("Sélection"),
          "star": tr("Étoile favori"), "accent": tr("Accent")}

BUILTIN = {
    "Clair": dict(zip(COLORS, "#f2f2f2 #1a1a1a #e4e4e4 #ffffff #e0e8f0 #dddddd #a9cdf5 #806000 #1d63b8".split())),
    "Sombre": dict(zip(COLORS, "#22252a #eeeeee #34383e #2b2e34 #30363f #3b4048 #2d5a8c #f0c040 #5aa0f0".split())),
}

LEVELS = ["petite_enfance", "préscolaire"] + [f"primaire_{n}" for n in range(1, 7)] + [f"secondaire_{n}" for n in range(1, 6)] + ["autres"]

SUBJECT_COLORS = {"français": "#d9534f", "mathématique": "#2f80ed", "sciences": "#27ae60", "univers_social_éthique": "#8e5a2b",
                  "anglais_langue_seconde": "#9b51e0", "activités_thématiques": "#f2994a", "musique": "#e056a0",
                  "francisation": "#00a3a3", "français_langue_seconde": "#c0392b", "autres": "#808080",
                  "culture_et_citoyenneté_québécoise": "#5b6abf", "épreuves_ministérielles": "#b8a000"}

ACTIONS = {"search": (tr("Chercher"), "Ctrl+F"), "print": (tr("Imprimer"), "Ctrl+P"), "close": (tr("Fermer la fenêtre du document"), "Ctrl+W"),
           "settings": (tr("Paramètres"), "Ctrl+,"), "panel": (tr("Panneau d’aperçu"), "Ctrl+Shift+A"),
           "clear": (tr("Effacer les filtres"), "Ctrl+Shift+X"), "expand": (tr("Tout déplier"), "Ctrl+Shift+E"),
           "collapse": (tr("Tout replier"), "Ctrl+Shift+R"), "export": (tr("Exporter en PDF"), "Ctrl+E"), "dark": (tr("Mode sombre"), "Ctrl+D")}

HEADER, DOC, LEVEL = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2

SIZE = QSize(320, 414)

DOCUMENTS = "application/x-bureau-documents"

DAYS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi")

MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()