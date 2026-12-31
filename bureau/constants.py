"""Application constants and stable UI identifiers."""
# Path from repository root: bureau/constants.py
import sys

from ._qt import QSize, Qt

MAC = sys.platform == "darwin"

CMD = "⌘" if MAC else "Ctrl+"

SETTINGS = [
    ("Apparence", "theme", "Thème", "system", "theme"),
    ("Apparence", "light_scheme", "Schéma quand l’ordinateur est clair", "Clair", "scheme"),
    ("Apparence", "dark_scheme", "Schéma quand l’ordinateur est sombre", "Sombre", "scheme"),
    ("Apparence", "schemes", "Couleurs (communes à tous les espaces)", {}, "editor"),
    ("Apparence", "font", "Police", "", "font"),
    ("Apparence", "text", "Taille du texte (0 = système)", 0, (0, 24)),
    ("Apparence", "size", "Taille des vignettes", 165, (100, 300)),
    ("Apparence", "titles", "Titres sous les vignettes", True, bool),
    ("Apparence", "lines", "Lignes par titre", 2, (1, 3)),
    ("Apparence", "bold", "Catégories en gras", True, bool),
    ("Apparence", "dots", "Afficher les matières sur les vignettes", True, bool),
    ("Barre d’outils", "buttons", "Boutons (cocher et glisser)",
     ["panel", "addpdf", "newfile", "newgroup", "clear", "expand", "collapse", "print", "export", "plist", "planner", "importzip", "backup",
      "restore", "dark", "settings", "size"], "buttons"),
    ("Catégories", "categories", "Catégories et matières", {}, "categories"),
    ("Raccourcis", "shortcuts", "Raccourcis", {}, "shortcuts"),
    ("Démarrage", "restore_search", "Rouvrir la dernière recherche et les filtres", True, bool),
    ("Démarrage", "sections", "Catégories à l’ouverture", "restore",
     [("Comme à la fermeture", "restore"), ("Toutes fermées", "closed"), ("Toutes ouvertes", "open")]),
    ("Ouverture", "open", "Ouvrir les documents", "app", [("Dans l’application", "app"), ("Lecteur PDF de l’ordinateur", "external")]),
    ("Ouverture", "ask_app", "Demander l’application au premier fichier d’un format", True, bool),
    ("Ouverture", "app_routes", "Applications par format", {}, "apps"),
    ("Ouverture", "print_dialog", "Fenêtre d’impression", "app" if sys.platform == "win32" else "system",
     [("De l’application", "app"), ("Du système", "system")]),
    ("Impression", "students", "Nombre d’élèves", 1, (1, 99)),
    ("Impression", "copies_exercises", "Copies par défaut : Exercices", "students",
     [("Nombre d’élèves", "students"), ("1 exemplaire", "one")]),
    ("Impression", "copies_answers", "Copies par défaut : Corrigé", "one",
     [("Nombre d’élèves", "students"), ("1 exemplaire", "one")]),
    ("Impression", "copies_all", "Copies par défaut : Tout", "one",
     [("Nombre d’élèves", "students"), ("1 exemplaire", "one")]),
    ("Recherche", "content", "Chercher dans les documents", True, bool),
    ("Recherche", "typos", "Tolérer les fautes de frappe", True, bool),
    ("Recherche", "synonyms", "Chercher aussi les synonymes", True, bool),
    ("Recherche", "best", "Afficher « Meilleurs résultats »", True, bool),
    ("Affichage", "sort", "Trier par", "title", [("Titre", "title"), ("Date d’ajout", "added"), ("Plus ouverts", "opens")]),
    ("Affichage", "show_fav", "Afficher « Favoris »", True, bool),
    ("Affichage", "show_recent", "Afficher « Ouverts récemment »", True, bool),
    ("Affichage", "recent_count", "Nombre de documents récents", 10, (5, 30)),
    ("Bibliothèque", "library", "Dossier (vide = dossier de départ)", "", "folder"),
    ("Bibliothèque", "scope", "Analyser", "library",
     [("Le dossier de la bibliothèque", "library"), ("+ Documents, Bureau et Téléchargements", "documents"),
      ("+ Les dossiers choisis ci-dessous", "custom")]),
    ("Bibliothèque", "folders", "Dossiers ajoutés", [], "folders"),
    ("Bibliothèque", "excluded", "Dossiers exclus de l’analyse", [], "excluded"),
    ("Indexation", "ocr", "Reconnaître le texte des PDF numérisés et des images (OCR)", True, bool),
]

BUTTONS = {"panel": "Panneau d’aperçu", "clear": "Effacer les filtres", "expand": "Tout déplier",
           "collapse": "Tout replier", "print": "Imprimer la sélection", "export": "Exporter en PDF",
           "plist": "Imprimer une liste", "planner": "Planificateur", "importzip": "Importer une liste (ZIP)",
           "backup": "Sauvegarder mes listes", "addpdf": "Ajouter des fichiers", "newfile": "Nouveau fichier", "newgroup": "Nouveau groupe", "restore": "Restaurer une sauvegarde", "dark": "Mode sombre",
           "settings": "Paramètres", "size": "Taille des vignettes"}

COLORS = {"window": "Fond", "text": "Texte", "buttons": "Boutons", "field": "Champ de recherche",
          "header": "En-têtes de catégorie", "hover": "Survol", "selection": "Sélection",
          "star": "Étoile favori", "accent": "Accent"}

BUILTIN = {
    "Clair": dict(zip(COLORS, "#f2f2f2 #1a1a1a #e4e4e4 #ffffff #e0e8f0 #dddddd #a9cdf5 #806000 #1d63b8".split())),
    "Sombre": dict(zip(COLORS, "#22252a #eeeeee #34383e #2b2e34 #30363f #3b4048 #2d5a8c #f0c040 #5aa0f0".split())),
}

LEVELS = ["petite_enfance", "préscolaire"] + [f"primaire_{n}" for n in range(1, 7)] + [f"secondaire_{n}" for n in range(1, 6)] + ["autres"]

SUBJECT_COLORS = {"français": "#d9534f", "mathématique": "#2f80ed", "sciences": "#27ae60", "univers_social_éthique": "#8e5a2b",
                  "anglais_langue_seconde": "#9b51e0", "activités_thématiques": "#f2994a", "musique": "#e056a0",
                  "francisation": "#00a3a3", "français_langue_seconde": "#c0392b", "autres": "#808080",
                  "culture_et_citoyenneté_québécoise": "#5b6abf", "épreuves_ministérielles": "#b8a000"}

ACTIONS = {"search": ("Chercher", "Ctrl+F"), "print": ("Imprimer", "Ctrl+P"), "close": ("Fermer la fenêtre du document", "Ctrl+W"),
           "settings": ("Paramètres", "Ctrl+,"), "panel": ("Panneau d’aperçu", "Ctrl+Shift+A"),
           "clear": ("Effacer les filtres", "Ctrl+Shift+X"), "expand": ("Tout déplier", "Ctrl+Shift+E"),
           "collapse": ("Tout replier", "Ctrl+Shift+R"), "export": ("Exporter en PDF", "Ctrl+E"), "dark": ("Mode sombre", "Ctrl+D")}

HEADER, DOC, LEVEL = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2

SIZE = QSize(320, 414)

DOCUMENTS = "application/x-bureau-documents"

DAYS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi")

MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()