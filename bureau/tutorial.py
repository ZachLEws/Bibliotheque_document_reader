"""A short tour of the window, offered once on a first installation and restarted from « Aide ».
It explains and points at things: it asks for no choice and changes no file."""
# Path from repository root: bureau/tutorial.py
import html

from . import actions, guide, modes, programmer, workspaces
from ._qt import (QDesktopServices, QDialog, QFrame, QHBoxLayout, QLabel, QPoint, QPushButton, QRect, Qt, QTimer,
                  QUrl, QVBoxLayout)
from .config import CFG
from .i18n import tr

KEY = "tutorial"  # "pending" until it is finished or skipped, then "done"


def schedule():
    """A first installation: offer the tutorial once the window is shown."""
    workspaces.registry().setValue(KEY, "pending")


def pending():
    """False for installations that existed before the tutorial: nothing was scheduled."""
    return workspaces.registry().value(KEY, "") == "pending"


def done():
    store = workspaces.registry()
    store.setValue(KEY, "done")
    store.sync()


def steps(window):
    """[(title, rich text, button text or None, action)] for what this window shows now."""
    found = []

    def add(title, text, button=None, action=None):
        found.append((title, text, button, action))

    def point(widget):
        return lambda: highlight(window, widget)

    folder = html.escape(str(window.lib))
    where = (tr("Cet espace montre ton dossier personnel, <b>{0}</b> : chaque dossier est un groupe.").format(folder) if window.home
             else tr("Tes fichiers vont dans <b>{0}</b>. Un sous-dossier devient un groupe. Tu peux aussi "
                     "glisser des fichiers sur la fenêtre : ce sont des copies qui sont ajoutées.").format(folder))
    add(tr("Ta bibliothèque"), where, tr("&Ouvrir le dossier"),
        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(window.lib))))

    text = tr("Écris un mot dans le champ de recherche. ") + guide.content_search()
    if not CFG["content"]:
        text += tr(" La recherche dans le contenu est désactivée : Paramètres › Recherche.")
    elif window.home and not window.indexing:
        text += tr(" Le contenu sera trouvé une fois l’indexation faite.")
    if modes.visible("search"):
        text += tr(" Les « Vues enregistrées » gardent une recherche et ses filtres.")

    def focus_search():
        window.activateWindow()
        window.search.setFocus()
        highlight(window, window.search)
    add(tr("Chercher"), text, tr("&Aller à la recherche"), focus_search)

    text = (tr("Sélectionne un fichier : <b>Espace</b> montre un aperçu sans l’ouvrir, <b>Entrée</b> ou un double-clic "
            "l’ouvre. « Modifier le texte » est proposé pour le texte, le code, les documents, tableurs et "
            "présentations récents ; la version précédente est gardée à l’enregistrement."))
    if modes.visible("windows"):
        text += tr(" Le panneau d’aperçu peut se détacher pour comparer deux documents.")
    if window.shown_ids:
        key = window.docs[window.shown_ids[0]]["key"]
        add(tr("Apercevoir, ouvrir, modifier"), text, tr("&Voir un aperçu"), lambda: actions.quick_preview(window, key))
    else:
        add(tr("Apercevoir, ouvrir, modifier"), text + tr(" Ajoute un premier fichier pour l’essayer."))

    if modes.visible("organize"):
        text = (tr("Le menu d’un document (clic droit ou touche Menu) permet de l’ajouter aux favoris ou à une liste, "
                "de le ranger dans un groupe ou de le mettre à la corbeille. Déplacer et jeter demandent une "
                "confirmation."))
    else:
        text = (tr("Le menu d’un document (clic droit ou touche Menu) l’ajoute aux favoris. « Nouveau groupe » crée "
                "un dossier. Les listes, les déplacements et la corbeille s’affichent avec la fonction "
                "« Organisation » (Paramètres › Interface)."))
    group = window.controls["newgroup"]
    add(tr("Organiser"), text, *((tr("&Montrer « Nouveau groupe »"), point(group)) if not group.isHidden() else ()))

    extras = []
    if modes.teaching():
        extras.append(tr("imprimer le corrigé, les exercices ou un livret"))
    if modes.visible("planner"):
        extras.append(tr("préparer la semaine dans le planificateur"))
    if modes.visible("output"):
        extras.append(tr("exporter en PDF ou en ZIP"))
    if window.programmer:
        chips = ", ".join(f"« {name} »" for name in programmer.SMART_VIEWS.values())
        extras.append(tr("retrouver tes projets avec les vues {0}").format(chips))
    if window.home:
        extras.append(tr("trouver les fichiers à l’intérieur des projets en les cherchant"))
    if modes.visible("projects"):
        extras.append(tr("ouvrir un projet dans sa propre fenêtre"))
    if extras:
        add(tr("Dans cet espace"), tr("Tu peux aussi :<ul>") + "".join(f"<li>{x}</li>" for x in extras) + "</ul>")

    add(tr("C’est tout"), tr("Le bouton « Aide » permet de revoir ce tutoriel et la liste des formats. L’interface se change "
        "dans Paramètres › Interface."), tr("&Montrer « Aide »"), point(window.help_button))
    return found


def highlight(window, widget):
    """Frame a widget of the window for a moment."""
    clear_highlight(window)
    frame = QFrame(window)
    frame.setObjectName("tutorialFrame")
    frame.setAttribute(Qt.WA_TransparentForMouseEvents)
    frame.setStyleSheet("#tutorialFrame { border: 3px solid #e8710a; border-radius: 6px; background: transparent; }")
    frame.setGeometry(QRect(widget.mapTo(window, QPoint(0, 0)), widget.size()).adjusted(-3, -3, 3, 3))
    frame.show()
    frame.raise_()
    window.tutorial_frame = frame
    QTimer.singleShot(4000, frame, frame.hide)


def clear_highlight(window):
    if window.tutorial_frame:
        window.tutorial_frame.hide()
        window.tutorial_frame.deleteLater()
        window.tutorial_frame = None


class Tutorial(QDialog):
    """Not modal: the window can be tried while it is read. Escape or closing it skips."""
    def __init__(self, window):
        super().__init__(window)
        self.library, self.at, self.steps = window, 0, []
        self.setWindowTitle(tr("Tutoriel"))
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        self.count = QLabel()
        self.title = QLabel(textFormat=Qt.PlainText)
        self.title.setStyleSheet("font-weight: bold;")
        self.text = QLabel(wordWrap=True, textFormat=Qt.RichText, alignment=Qt.AlignTop)
        self.text.setMinimumHeight(130)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        for widget in (self.count, self.title, self.text):
            layout.addWidget(widget)
        self.try_button = QPushButton()
        self.try_button.clicked.connect(lambda _: self.steps[self.at][3]())
        layout.addWidget(self.try_button, alignment=Qt.AlignLeft)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.skip_button, self.restart_button = QPushButton(tr("&Passer")), QPushButton(tr("&Recommencer"))
        self.back_button, self.next_button = QPushButton(tr("Pré&cédent")), QPushButton()
        self.skip_button.clicked.connect(lambda _: self.reject())
        self.restart_button.clicked.connect(lambda _: self.restart())
        self.back_button.clicked.connect(lambda _: self.go(self.at - 1))
        self.next_button.clicked.connect(lambda _: self.forward())
        row.addWidget(self.skip_button)
        row.addWidget(self.restart_button)
        row.addStretch()
        row.addWidget(self.back_button)
        row.addWidget(self.next_button)
        self.finished.connect(self.end)
        self.restart()

    def restart(self):
        self.steps = steps(self.library)
        self.go(0)

    def refresh(self):
        """The interface mode changed: same place, other steps."""
        self.steps = steps(self.library)
        self.go(self.at)

    def go(self, at):
        clear_highlight(self.library)
        self.at = max(0, min(at, len(self.steps) - 1))
        title, text, button, _ = self.steps[self.at]
        self.count.setText(tr("Étape {0} sur {1}").format(self.at + 1, len(self.steps)))
        self.title.setText(title)
        self.text.setText(text)
        self.text.setAccessibleName(title)
        self.try_button.setVisible(bool(button))
        self.try_button.setText(button or "")
        self.back_button.setEnabled(self.at > 0)
        self.next_button.setText(tr("&Terminer") if self.at == len(self.steps) - 1 else tr("&Suivant"))
        self.next_button.setDefault(True)

    def forward(self):
        if self.at == len(self.steps) - 1:
            self.accept()
        else:
            self.go(self.at + 1)

    def end(self, _):
        done()
        clear_highlight(self.library)
        self.library.tutorial = None
        self.deleteLater()


def show(window):
    """Open the tutorial at its first step, or bring back the open one there."""
    if window.tutorial:
        window.tutorial.restart()
    else:
        window.tutorial = Tutorial(window)
        window.tutorial.show()
        corner = window.frameGeometry().bottomRight()  # away from the search field
        size = window.tutorial.sizeHint()
        window.tutorial.move(corner.x() - size.width() - 40, corner.y() - size.height() - 90)
    window.tutorial.raise_()
    window.tutorial.activateWindow()
    window.tutorial.next_button.setFocus()
    return window.tutorial
