"""The support center: what can be done with each file type here, and what the optional
tools add. Shown from the welcome dialog and from the settings. Everything here works offline."""
# Path from repository root: bureau/guide.py
from importlib.util import find_spec

from . import cards, programmer, support, workspaces
from ._qt import (QDialog, QDialogButtonBox, QImageReader, QLabel, QLineEdit, Qt, QTabWidget, QTextBrowser,
                  QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from .config import CFG
from .indexing import OCR_READY, tesseract_status


def owner(widget):
    """The library window a dialog belongs to, or None."""
    while widget is not None and not hasattr(widget, "office"):
        widget = widget.parent()
    return widget


def office_state(window=None):
    """(can be used now, why not). The application looks for it when it starts."""
    found = cards.find_office()
    if found and window is not None and not window.office:
        return False, "redémarre Bibliothèque pour utiliser LibreOffice"
    return bool(found), "" if found else "LibreOffice requis"


def table(window=None):
    """The rows of support.rows for what is on this computer and shown by this window."""
    from . import modes  # modes imports this module for its welcome dialog
    office, office_missing = office_state(window)
    return support.rows(
        home=window.home if window else workspaces.is_home(),
        programmer=window.programmer if window else programmer.active(),
        ocr_ready=tesseract_status() == OCR_READY, ocr_on=CFG["ocr"], office=office, office_missing=office_missing,
        image_formats={bytes(x).decode().lower() for x in QImageReader.supportedImageFormats()},
        pdf_external=CFG["open"] == "external", pdf_tools=modes.visible("projects") or modes.teaching())


def optional_tools(window=None):
    """The tools that add features: name, whether it is there, what it adds, what works
    without it and how to install it. Looked for now; the app itself looks at startup."""
    ocr = tesseract_status()
    tools = [
        {"name": "Reconnaissance de texte (Tesseract, français et anglais)", "ready": ocr == OCR_READY,
         "status": ocr,
         "adds": "Chercher dans les PDF numérisés (des images de pages) et le texte visible des images.",
         "without": "Ces PDF et ces images s’affichent et se trouvent par leur nom, mais pas par leur contenu.",
         "setup": "Windows : <a href='https://github.com/UB-Mannheim/tesseract/wiki'>installateur Tesseract</a>, "
                  "en cochant la langue française. macOS : <code>brew install tesseract tesseract-lang</code>. "
                  "Redémarre ensuite Bibliothèque, puis Paramètres › Bibliothèque › « Faire / refaire "
                  "l’indexation… »."},
        {"name": "Convertisseur de documents (LibreOffice)", "ready": office_state(window)[0],
         "status": office_state(window)[1] if cards.find_office() else "",
         "adds": "Image de la première page des documents et présentations, impression et export PDF des "
                 "documents et tableurs.",
         "without": "L’aperçu du texte fonctionne quand même ; « Ouvrir » utilise tes applications.",
         "setup": "<a href='https://www.libreoffice.org/download/'>Télécharger LibreOffice</a>, puis redémarre "
                  "Bibliothèque."},
    ]
    if not find_spec("pygments"):  # included in the installed application
        tools.append({"name": "Coloration du code (Pygments)", "ready": False,
                      "adds": "Une coloration plus précise dans l’aperçu et l’éditeur.",
                      "without": "Une coloration plus simple est utilisée.",
                      "setup": "<code>pip install Pygments</code>, pour une exécution depuis le code source."})
    return tools


def summary():
    """One line about what is missing, for the welcome dialog."""
    missing = [tool["name"] for tool in optional_tools() if not tool["ready"]]
    if not missing:
        return "Les outils facultatifs sont installés. Tout fonctionne sans Internet."
    return f"Facultatif et absent de cet ordinateur : {' ; '.join(missing)}. Le reste fonctionne sans Internet."


def content_search():
    """What the current workspace looks inside."""
    preset = workspaces.all_spaces().get(workspaces.current(), {}).get("preset")
    if preset in ("utilisateur", "programmeur"):
        return "Dans cet espace, la recherche lit les PDF et les fichiers texte, code et bureautiques."
    return ("Dans cet espace, la recherche lit le contenu des <b>PDF</b> ; les autres fichiers se trouvent par leur "
            "nom. Pour chercher aussi dans leur texte, ajoute l’espace « Utilisateur » ou « Programmeur ».")


def html(window=None):
    tools = "".join(
        f"<p><b>{t['name']}</b> : {'installé' if t['ready'] else 'absent'}"
        f"{'' if t['ready'] or not t.get('status') else ' — ' + t['status']}<br>{t['adds']}"
        + ("" if t["ready"] else f"<br>Sans lui : {t['without']}<br>Installation : {t['setup']}")
        + "</p>" for t in optional_tools(window))
    return f"""
<h3>Chercher dans les fichiers</h3>
<p>{content_search()}</p>
<p>Le détail pour chaque format est dans l’onglet « Par format ».</p>
<h3>Organiser sans risque</h3>
<p>L’indexation et l’aperçu ne modifient jamais tes fichiers. Ajouter un fichier en fait une copie. Déplacer un
fichier ou le mettre à la corbeille demande une confirmation.</p>
<h3>Outils facultatifs</h3>
{tools}
<p>Aucun compte ni modèle d’intelligence artificielle n’est nécessaire. La recherche, l’aperçu et la
reconnaissance de texte se font sur cet ordinateur : tes fichiers ne sont envoyés nulle part.</p>
"""


def notes(window=None):
    """What applies to the whole table."""
    from . import modes
    lines = ["Ce tableau décrit ce qui marche sur cet ordinateur, dans l’espace actuel. Les fichiers en ligne "
             "seulement, abîmés ou protégés par mot de passe peuvent faire exception. Tout format pris en "
             "charge peut aussi être partagé en ZIP."]
    if window is not None and not window.indexing:
        lines.append("L’indexation n’est pas activée : pour l’instant, la recherche ne trouve que les noms.")
    if not modes.visible("output"):
        lines.append("Le mode d’interface actuel masque l’export en PDF et en ZIP.")
    return " ".join(lines)


def formats_page(window):
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.addWidget(QLabel(notes(window), wordWrap=True))
    search = QLineEdit(placeholderText="Chercher : .docx, image, imprimer, LibreOffice…", clearButtonEnabled=True)
    search.setAccessibleName("Chercher un format")
    layout.addWidget(search)
    tree = QTreeWidget()
    tree.setAccessibleName("Prise en charge par format")
    tree.setRootIsDecorated(False)
    tree.setHeaderLabels([title for title, _ in support.COLUMNS])
    rows = table(window)
    for row in rows:
        item = QTreeWidgetItem(tree, [row[key] for _, key in support.COLUMNS])
        for column in range(len(support.COLUMNS)):
            item.setToolTip(column, item.text(column))
    for column, width in enumerate((180, 180, 175, 175, 175, 150)):
        tree.setColumnWidth(column, width)
    layout.addWidget(tree)
    # the columns are narrow: the selected row is written out in full
    detail = QLabel(wordWrap=True, textFormat=Qt.PlainText)
    detail.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    layout.addWidget(detail)
    nothing = "Aucun format ne correspond. Les autres fichiers se trouvent par leur nom dans l’espace Utilisateur."

    def show_row():
        item = tree.currentItem()
        if item is None or item.isHidden():
            detail.setText("" if any(not tree.topLevelItem(n).isHidden() for n in range(len(rows))) else nothing)
        else:
            detail.setText("\n".join(f"{title} : {item.text(n)}" for n, (title, _) in enumerate(support.COLUMNS)))

    def narrow(query):
        for n, row in enumerate(rows):
            tree.topLevelItem(n).setHidden(not support.matches(row, query))
        show_row()
    search.textChanged.connect(narrow)
    tree.currentItemChanged.connect(lambda *_: show_row())
    return page


def dialog(parent=None):
    window, library = QDialog(parent), owner(parent)
    window.setWindowTitle("Formats et outils facultatifs")
    window.resize(1120, 660)
    layout = QVBoxLayout(window)
    tabs = QTabWidget()
    tabs.addTab(formats_page(library), "Par format")
    text = QTextBrowser(openExternalLinks=True)
    text.setTextInteractionFlags(Qt.TextBrowserInteraction)  # links are reachable with Tab
    text.setHtml(html(library))
    tabs.addTab(text, "Outils facultatifs")
    layout.addWidget(tabs)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.button(QDialogButtonBox.Close).setText("Fermer")
    buttons.button(QDialogButtonBox.Close).setAutoDefault(False)  # Enter in the search must not close
    buttons.rejected.connect(window.reject)
    layout.addWidget(buttons)
    return window


def show(parent=None):
    window = dialog(parent)
    window.exec()
    window.deleteLater()
