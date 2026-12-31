"""What the application reads and previews, and what its optional tools add.
Shown from the welcome dialog and from the settings. Everything here works offline."""
# Path from repository root: bureau/guide.py
from importlib.util import find_spec

from . import cards, workspaces
from ._qt import QDialog, QDialogButtonBox, Qt, QTextBrowser, QVBoxLayout
from .indexing import OCR_READY, tesseract_status


def optional_tools():
    """The tools that add features: name, whether it is there, what it adds, what works
    without it and how to install it. Looked for now; the app itself looks at startup."""
    ocr = tesseract_status()
    tools = [
        {"name": "Reconnaissance de texte (Tesseract, français et anglais)", "ready": ocr == OCR_READY,
         "status": ocr,
         "adds": "Chercher dans les PDF numérisés (des images de pages).",
         "without": "Ces PDF s’affichent et se trouvent par leur nom, mais pas par leur contenu.",
         "setup": "Windows : <a href='https://github.com/UB-Mannheim/tesseract/wiki'>installateur Tesseract</a>, "
                  "en cochant la langue française. macOS : <code>brew install tesseract tesseract-lang</code>. "
                  "Redémarre ensuite Bibliothèque, puis Paramètres › Bibliothèque › « Faire / refaire "
                  "l’indexation… »."},
        {"name": "Convertisseur de documents (LibreOffice)", "ready": bool(cards.find_office()),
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


def html():
    tools = "".join(
        f"<p><b>{t['name']}</b> : {'installé' if t['ready'] else 'absent'}"
        f"{'' if t['ready'] or not t.get('status') else ' — ' + t['status']}<br>{t['adds']}"
        + ("" if t["ready"] else f"<br>Sans lui : {t['without']}<br>Installation : {t['setup']}")
        + "</p>" for t in optional_tools())
    return f"""
<h3>Chercher dans les fichiers</h3>
<p>{content_search()}</p>
<ul>
<li>PDF : dans tous les espaces.</li>
<li>Texte, Markdown, code, CSV, JSON, XML, Word (.docx), PowerPoint (.pptx), Excel (.xlsx), OpenDocument et EPUB :
dans les espaces « Utilisateur » et « Programmeur » (les 400 000 premiers caractères).</li>
<li>Par le nom seulement : anciens .doc, .xls et .ppt, RTF, images, archives, audio, vidéo et autres formats.</li>
</ul>
<h3>Apercevoir avant d’ouvrir</h3>
<p>Sélectionne un fichier et appuie sur Espace : PDF, images, texte, code, Markdown, tableaux CSV et le texte des
documents Word, PowerPoint, Excel, OpenDocument et EPUB.</p>
<h3>Organiser sans risque</h3>
<p>L’indexation et l’aperçu ne modifient jamais tes fichiers. Ajouter un fichier en fait une copie. Déplacer un
fichier ou le mettre à la corbeille demande une confirmation.</p>
<h3>Outils facultatifs</h3>
{tools}
<p>Aucun compte ni modèle d’intelligence artificielle n’est nécessaire. La recherche, l’aperçu et la
reconnaissance de texte se font sur cet ordinateur : tes fichiers ne sont envoyés nulle part.</p>
"""


def dialog(parent=None):
    window = QDialog(parent)
    window.setWindowTitle("Formats et outils facultatifs")
    window.resize(620, 560)
    layout = QVBoxLayout(window)
    text = QTextBrowser(openExternalLinks=True)
    text.setTextInteractionFlags(Qt.TextBrowserInteraction)  # links are reachable with Tab
    text.setHtml(html())
    layout.addWidget(text)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.button(QDialogButtonBox.Close).setText("Fermer")
    buttons.rejected.connect(window.reject)
    layout.addWidget(buttons)
    return window


def show(parent=None):
    window = dialog(parent)
    window.exec()
    window.deleteLater()
