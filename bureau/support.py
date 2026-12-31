"""What the application does with each file type on this computer. Every answer comes from the
function the application itself uses to decide, so the table follows the code."""
# Path from repository root: bureau/support.py
from pathlib import Path

from . import filetypes
from .indexing import EXTRACTED, SPREADSHEETS, TEXT_LIMIT, has_text, searchable
from .paths import norm
from .i18n import tr

# (title of the column, key of a row)
COLUMNS = ((tr("Type de fichier"), "name"), (tr("Recherche"), "search"), (tr("Aperçu"), "preview"),
           (tr("Modifier ici"), "edit"), (tr("Ouvrir"), "open"), (tr("Imprimer / PDF"), "output"))


def rows(*, home, programmer, ocr_ready, ocr_on, office, office_missing, image_formats, pdf_external, pdf_tools):
    """One dict per supported extension, plus projects and other files.
    office: LibreOffice can be used now; office_missing: why not. image_formats: what Qt reads."""
    # these import the interface, which imports the guide: only when the table is asked for
    from . import actions, cards, printing, quickview, sheets, slides, richdoc, textfile

    def mb(size):
        return tr("{0} Mo").format(size // 1024 ** 2)

    def search(path, kind):
        if not searchable(path, kind, home, programmer):
            later = tr(" (contenu dans les espaces Utilisateur et Programmeur)") if has_text(path) else ""
            return tr("Nom seulement") + later
        if kind == filetypes.PDF:
            if not ocr_ready:
                return tr("Contenu, sauf les PDF numérisés (Tesseract indisponible)")
            return tr("Contenu, PDF numérisés compris") if ocr_on else tr("Contenu, sauf les PDF numérisés (OCR désactivé)")
        if kind == "image":
            if not ocr_ready:
                return tr("Nom seulement (Tesseract indisponible)")
            return tr("Texte visible (OCR, 20 Mo et 40 mégapixels au plus)") if ocr_on else tr("Nom seulement (OCR désactivé)")
        if path.suffix in SPREADSHEETS:
            return tr("Valeurs des cellules (les dates comme des nombres)")
        return tr("Contenu ({0} 000 premiers caractères)").format(TEXT_LIMIT // 1000)

    def preview(path, kind):
        how = quickview.preview_kind(path, kind)
        suffix = path.suffix
        if how == "pages":
            return tr("Pages (les {0} premières dans l’aperçu)").format(quickview.PAGES)
        if how == "picture":
            return "Image" if suffix[1:] in image_formats else tr("Non : format illisible sur cet ordinateur")
        if how != "text":
            return tr("Non")
        if suffix in quickview.TABLES:
            return tr("Tableau ({0} lignes, {1} colonnes au plus)").format(quickview.ROWS, quickview.COLUMNS)
        if suffix in SPREADSHEETS:
            return tr("Valeurs des cellules, sans mise en page (dates en nombres)")
        if suffix in EXTRACTED:
            return tr("Texte seul, sans mise en page")
        return tr("Markdown mis en forme") if suffix in (".md", ".markdown") else tr("Texte")

    def edit(path, kind):
        how, suffix = actions.editor_kind(path, kind), path.suffix
        if how == "table":
            limit = textfile.EDIT_LIMIT if suffix in (".csv", ".tsv") else sheets.FILE_LIMIT
            return tr("Cellules du tableau (jusqu’à {0})").format(mb(limit))
        if how == "slides":
            return tr("Texte et ordre des diapositives ({0}, {1} diapositives au plus)").format(mb(slides.FILE_LIMIT), slides.SLIDES)
        if how == "formatted":
            return tr("Texte, gras, italique, souligné (jusqu’à {0})").format(mb(richdoc.FILE_LIMIT))
        if how == "text":
            return tr("Texte brut (jusqu’à {0})").format(mb(textfile.EDIT_LIMIT))
        if kind == filetypes.PDF:
            return tr("Non (voir « Outils PDF » dans le menu ⋮)") if pdf_tools else tr("Non")
        if suffix in (*richdoc.LEGACY, *sheets.LEGACY, *slides.LEGACY):
            return tr("Non : ancien format, en lecture seule")
        return tr("Non (application externe)")

    def opening(path, kind):
        if kind == filetypes.PDF:
            return tr("Application de l’ordinateur") if pdf_external else tr("Visionneuse intégrée")
        if path.suffix in filetypes.RUNNABLE:
            return tr("Application choisie, sinon le dossier : jamais exécuté")
        if path.suffix == ".zip":
            return tr("Navigateur d’archive intégré, ou l’application choisie")
        return tr("Application choisie ou celle de l’ordinateur, s’il y en a une")

    def output(path):
        how = printing.print_route(path.suffix)
        if how == "pdf":
            return tr("Oui")
        if how == "picture":
            return tr("Oui, une page") if path.suffix[1:] in image_formats else tr("Non : format illisible sur cet ordinateur")
        if how == "office":
            return tr("Oui, avec LibreOffice") if office else tr("Non : {0}").format(office_missing)
        return tr("Non")

    out = []
    for kind, (name, extensions) in filetypes.KINDS.items():
        for extension in extensions.split():
            path = Path("x." + extension)
            out.append({"extension": "." + extension, "name": f".{extension} · {name}", "search": search(path, kind),
                        "preview": preview(path, kind), "edit": edit(path, kind), "open": opening(path, kind),
                        "output": output(path)})
    out.append({"extension": "", "name": tr("Dossier de projet"),
                "search": tr("README et manifestes") if searchable(Path("x"), filetypes.PROJECT, home, programmer)
                else tr("Nom seulement"),
                "preview": tr("README, sinon la liste du contenu"), "edit": tr("Les fichiers texte à la racine et au choix"),
                "open": tr("Dans une fenêtre de recherche à part"), "output": tr("Non")})
    out.append({"extension": "", "name": tr("Autre fichier (espace Utilisateur)"), "search": tr("Nom seulement"),
                "preview": tr("Non"), "edit": tr("Non"), "open": tr("Application de l’ordinateur, s’il y en a une"),
                "output": tr("Non")})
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
