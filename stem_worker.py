
import traceback

from PySide6.QtCore import QThread, Signal

from stem_separator import StemSeparator


class StemWorker(QThread):

    # Segnali comunicati all'interfaccia.
    progress = Signal(str)
    finished_successfully = Signal(str, dict)
    failed = Signal(str, str)

    def __init__(
        self,
        file_path,
        track_id,
        parent=None
    ):
        super().__init__(parent)

        self.file_path = str(file_path)
        self.track_id = str(track_id)

        self.separator = StemSeparator()

    def report_progress(self, message):
        self.progress.emit(str(message))

    def run(self):
        try:
            self.progress.emit(
                "Preparazione della separazione audio..."
            )

            stems = self.separator.separate(
                file_path=self.file_path,
                track_id=self.track_id,
                progress_callback=self.report_progress
            )

            required = (
                "vocals",
                "drums",
                "bass",
                "other"
            )

            for name in required:
                if name not in stems:
                    raise RuntimeError(
                        f"Stem mancante: {name}"
                    )

            self.progress.emit(
                "Separazione completata!"
            )

            self.finished_successfully.emit(
                self.track_id,
                stems
            )

        except Exception as error:
            details = (
                f"{error}\n\n"
                f"{traceback.format_exc()}"
            )

            self.failed.emit(
                self.track_id,
                details
            )
