"""What the application does with each file type on this computer. Every answer comes from the
function the application itself uses to decide, so the table follows the code."""
# Path from repository root: bureau/support.py
from pathlib import Path

from . import filetypes
from .indexing import EXTRACTED, SPREADSHEETS, TEXT_LIMIT, has_text, searchable
from .paths import norm

# (title of the column, key of a row)
COLUMNS = (("Type de fichier", "name"), ("Recherche", "search"), ("Aperçu", "preview"),
           ("Modifier ici", "edit"), ("Ouvrir", "open"), ("Imprimer / PDF", "output"))


def rows(*, home, programmer, ocr_ready, ocr_on, office, office_missing, image_formats, pdf_external, pdf_tools):
    """One dict per supported extension, plus projects and other files.
    office: LibreOffice can be used now; office_missing: why not. image_formats: what Qt reads."""
    # these import the interface, which imports the guide: only when the table is asked for
    from . import actions, cards, printing, quickview, sheets, slides, richdoc, textfile

    def mb(size):
        return f"{size // 1024 ** 2} Mo"

    def search(path, kind):
        if not searchable(path, kind, home, programmer):
            later = " (contenu dans les espaces Utilisateur et Programmeur)" if has_text(path) else ""
            return "Nom seulement" + later
        if kind == filetypes.PDF:
            if not ocr_ready:
                return "Contenu, sauf les PDF numérisés (Tesseract indisponible)"
            return "Contenu, PDF numérisés compris" if ocr_on else "Contenu, sauf les PDF numérisés (OCR désactivé)"
        if kind == "image":
            if not ocr_ready:
                return "Nom seulement (Tesseract indisponible)"
            return "Texte visible (OCR, 20 Mo et 40 mégapixels au plus)" if ocr_on else "Nom seulement (OCR désactivé)"
        if path.suffix in SPREADSHEETS:
            return "Valeurs des cellules (les dates comme des nombres)"
        return f"Contenu ({TEXT_LIMIT // 1000} 000 premiers caractères)"

    def preview(path, kind):
        how = quickview.preview_kind(path, kind)
        suffix = path.suffix
        if how == "pages":
            return f"Pages (les {quickview.PAGES} premières dans l’aperçu)"
        if how == "picture":
            return "Image" if suffix[1:] in image_formats else "Non : format illisible sur cet ordinateur"
        if how != "text":
            return "Non"
        if suffix in quickview.TABLES:
            return f"Tableau ({quickview.ROWS} lignes, {quickview.COLUMNS} colonnes au plus)"
        if suffix in SPREADSHEETS:
            return "Valeurs des cellules, sans mise en page (dates en nombres)"
        if suffix in EXTRACTED:
            return "Texte seul, sans mise en page"
        return "Markdown mis en forme" if suffix in (".md", ".markdown") else "Texte"

    def edit(path, kind):
        how, suffix = actions.editor_kind(path, kind), path.suffix
        if how == "table":
            limit = textfile.EDIT_LIMIT if suffix in (".csv", ".tsv") else sheets.FILE_LIMIT
            return f"Cellules du tableau (jusqu’à {mb(limit)})"
        if how == "slides":
            return f"Texte et ordre des diapositives ({mb(slides.FILE_LIMIT)}, {slides.SLIDES} diapositives au plus)"
        if how == "formatted":
            return f"Texte, gras, italique, souligné (jusqu’à {mb(richdoc.FILE_LIMIT)})"
        if how == "text":
            return f"Texte brut (jusqu’à {mb(textfile.EDIT_LIMIT)})"
        if kind == filetypes.PDF:
            return "Non (voir « Outils PDF » dans le menu ⋮)" if pdf_tools else "Non"
        if suffix in (*richdoc.LEGACY, *sheets.LEGACY, *slides.LEGACY):
            return "Non : ancien format, en lecture seule"
        return "Non (application externe)"

    def opening(path, kind):
        if kind == filetypes.PDF:
            return "Application de l’ordinateur" if pdf_external else "Visionneuse intégrée"
        if path.suffix in filetypes.RUNNABLE:
            return "Application choisie, sinon le dossier : jamais exécuté"
        if path.suffix == ".zip":
            return "Navigateur d’archive intégré, ou l’application choisie"
        return "Application choisie ou celle de l’ordinateur, s’il y en a une"

    def output(path):
        how = printing.print_route(path.suffix)
        if how == "pdf":
            return "Oui"
        if how == "picture":
            return "Oui, une page" if path.suffix[1:] in image_formats else "Non : format illisible sur cet ordinateur"
        if how == "office":
            return "Oui, avec LibreOffice" if office else f"Non : {office_missing}"
        return "Non"

    out = []
    for kind, (name, extensions) in filetypes.KINDS.items():
        for extension in extensions.split():
            path = Path("x." + extension)
            out.append({"extension": "." + extension, "name": f".{extension} · {name}", "search": search(path, kind),
                        "preview": preview(path, kind), "edit": edit(path, kind), "open": opening(path, kind),
                        "output": output(path)})
    out.append({"extension": "", "name": "Dossier de projet",
                "search": "README et manifestes" if searchable(Path("x"), filetypes.PROJECT, home, programmer)
                else "Nom seulement",
                "preview": "README, sinon la liste du contenu", "edit": "Les fichiers texte à la racine et au choix",
                "open": "Dans une fenêtre de recherche à part", "output": "Non"})
    out.append({"extension": "", "name": "Autre fichier (espace Utilisateur)", "search": "Nom seulement",
                "preview": "Non", "edit": "Non", "open": "Application de l’ordinateur, s’il y en a une",
                "output": "Non"})
    return out


def matches(row, query):
    """Every word must be in the row. An extension (".doc") means that one only."""
    for word in query.casefold().split():
        if word.startswith(".") and len(word) > 1:
            if row["extension"] != word:
                return False
        elif norm(word) not in norm(" ".join(row[key] for _, key in COLUMNS)):
            return False
    return True
