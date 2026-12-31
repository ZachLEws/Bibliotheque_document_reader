"""The support center: what can be done with each file type here, and what the optional
tools add. Shown from the welcome dialog and from the settings. Everything here works offline."""
# Path from repository root: bureau/guide.py
from importlib.util import find_spec

from . import cards, programmer, support, workspaces
from ._qt import (QDialog, QDialogButtonBox, QImageReader, QLabel, QLineEdit, Qt, QTabWidget, QTextBrowser,
                  QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from .config import CFG
from .indexing import OCR_READY, tesseract_status
from .i18n import tr


def owner(widget):
    """The library window a dialog belongs to, or None."""
    while widget is not None and not hasattr(widget, "office"):
        widget = widget.parent()
    return widget


def office_state(window=None):
    """(can be used now, why not). The application looks for it when it starts."""
    found = cards.find_office()
    if found and window is not None and not window.office:
        return False, tr("redémarre Bibliothèque pour utiliser LibreOffice")
    return bool(found), "" if found else tr("LibreOffice requis")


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
        {"name": tr("Reconnaissance de texte (Tesseract, français et anglais)"), "ready": ocr == OCR_READY,
         "status": ocr,
         "adds": tr("Chercher dans les PDF numérisés (des images de pages) et le texte visible des images."),
         "without": tr("Ces PDF et ces images s’affichent et se trouvent par leur nom, mais pas par leur contenu."),
         "setup": tr("Windows : <a href='https://github.com/UB-Mannheim/tesseract/wiki'>installateur Tesseract</a>, "
                  "en cochant la langue française. macOS : <code>brew install tesseract tesseract-lang</code>. "
                  "Redémarre ensuite Bibliothèque, puis Paramètres › Bibliothèque › « Faire / refaire "
                  "l’indexation… ».")},
        {"name": tr("Convertisseur de documents (LibreOffice)"), "ready": office_state(window)[0],
         "status": office_state(window)[1] if cards.find_office() else "",
         "adds": tr("Image de la première page des documents et présentations, impression et export PDF des "
                 "documents et tableurs."),
         "without": tr("L’aperçu du texte fonctionne quand même ; « Ouvrir » utilise tes applications."),
         "setup": tr("<a href='https://www.libreoffice.org/download/'>Télécharger LibreOffice</a>, puis redémarre "
                  "Bibliothèque.")},
    ]
    if not find_spec("pygments"):  # included in the installed application
        tools.append({"name": tr("Coloration du code (Pygments)"), "ready": False,
                      "adds": tr("Une coloration plus précise dans l’aperçu et l’éditeur."),
                      "without": tr("Une coloration plus simple est utilisée."),
                      "setup": tr("<code>pip install Pygments</code>, pour une exécution depuis le code source.")})
    return tools


def summary():
    """One line about what is missing, for the welcome dialog."""
    missing = [tool["name"] for tool in optional_tools() if not tool["ready"]]
    if not missing:
        return tr("Les outils facultatifs sont installés. Tout fonctionne sans Internet.")
    return tr("Facultatif et absent de cet ordinateur : {0}. Le reste fonctionne sans Internet.").format(' ; '.join(missing))


def content_search():
    """What the current workspace looks inside."""
    preset = workspaces.all_spaces().get(workspaces.current(), {}).get("preset")
    if preset in ("utilisateur", "programmeur"):
        return tr("Dans cet espace, la recherche lit les PDF et les fichiers texte, code et bureautiques.")
    return (tr("Dans cet espace, la recherche lit le contenu des <b>PDF</b> ; les autres fichiers se trouvent par leur "
            "nom. Pour chercher aussi dans leur texte, ajoute l’espace « Utilisateur » ou « Programmeur »."))


def html(window=None):
    tools = "".join(
        tr("<p><b>{0}</b> : {1}{2}<br>{3}").format(t['name'], tr('installé') if t['ready'] else 'absent', '' if t['ready'] or not t.get('status') else ' — ' + t['status'], t['adds'])
        + ("" if t["ready"] else tr("<br>Sans lui : {0}<br>Installation : {1}").format(t['without'], t['setup']))
        + "</p>" for t in optional_tools(window))
    return tr("\n<h3>Chercher dans les fichiers</h3>\n<p>{0}</p>\n<p>Le détail pour chaque format est dans "
            "l’onglet « Par format ».</p>\n<h3>Organiser sans risque</h3>\n<p>L’indexation et l’aperçu "
            "ne modifient jamais tes fichiers. Ajouter un fichier en fait une copie. Déplacer "
            "un\nfichier ou le mettre à la corbeille demande une confirmation.</p>\n<h3>Outils "
            "facultatifs</h3>\n{1}\n<p>Aucun compte ni modèle d’intelligence artificielle n’est "
            "nécessaire. La recherche, l’aperçu et la\nreconnaissance de texte se font sur cet "
            "ordinateur : tes fichiers ne sont envoyés nulle part.</p>\n").format(content_search(), tools)


def notes(window=None):
    """What applies to the whole table."""
    from . import modes
    lines = [tr("Ce tableau décrit ce qui marche sur cet ordinateur, dans l’espace actuel. Les fichiers en ligne "
             "seulement, abîmés ou protégés par mot de passe peuvent faire exception. Tout format pris en "
             "charge peut aussi être partagé en ZIP.")]
    if window is not None and not window.indexing:
        lines.append(tr("L’indexation n’est pas activée : pour l’instant, la recherche ne trouve que les noms."))
    if not modes.visible("output"):
        lines.append(tr("Le mode d’interface actuel masque l’export en PDF et en ZIP."))
    return " ".join(lines)


def formats_page(window):
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.addWidget(QLabel(notes(window), wordWrap=True))
    search = QLineEdit(placeholderText=tr("Chercher : .docx, image, imprimer, LibreOffice…"), clearButtonEnabled=True)
    search.setAccessibleName(tr("Chercher un format"))
    layout.addWidget(search)
    tree = QTreeWidget()
    tree.setAccessibleName(tr("Prise en charge par format"))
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
    nothing = tr("Aucun format ne correspond. Les autres fichiers se trouvent par leur nom dans l’espace Utilisateur.")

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
    window.setWindowTitle(tr("Formats et outils facultatifs"))
    window.resize(1120, 660)
    layout = QVBoxLayout(window)
    tabs = QTabWidget()
    tabs.addTab(formats_page(library), tr("Par format"))
    text = QTextBrowser(openExternalLinks=True)
    text.setTextInteractionFlags(Qt.TextBrowserInteraction)  # links are reachable with Tab
    text.setHtml(html(library))
    tabs.addTab(text, tr("Outils facultatifs"))
    layout.addWidget(tabs)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.button(QDialogButtonBox.Close).setText(tr("Fermer"))
    buttons.button(QDialogButtonBox.Close).setAutoDefault(False)  # Enter in the search must not close
    buttons.rejected.connect(window.reject)
    layout.addWidget(buttons)
    return window


def show(parent=None):
    window = dialog(parent)
    window.exec()
    window.deleteLater()
