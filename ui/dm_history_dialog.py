"""Read past conversations individually, without mixing their messages."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QListWidget, QTextEdit, QVBoxLayout

from .accessibility import make_text_view_navigable


def show_history(parent, records, load):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Previous conversations")
    dialog.setMinimumSize(480, 400)
    layout = QVBoxLayout(dialog)
    explanation = QLabel("Choose a separate saved conversation. Earlier account-wide history may contain messages from several clients.")
    explanation.setWordWrap(True)
    layout.addWidget(explanation)
    listing = QListWidget(dialog)
    listing.setAccessibleName("Saved conversations")
    layout.addWidget(listing)
    history = QTextEdit(dialog)
    make_text_view_navigable(history, "Archived message history")
    layout.addWidget(history, 1)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    def selected(row):
        messages = load(records[row]["key"]) if 0 <= row < len(records) else []
        history.setPlainText("\n".join(f"{message.get('sender', '')}: {message.get('message', '')}" for message in messages))

    listing.currentRowChanged.connect(selected)
    for record in records:
        listing.addItem(record["label"])
    if records:
        listing.setCurrentRow(0)
    else:
        history.setPlainText("No saved conversations.")
    listing.setFocus()
    dialog.exec()
