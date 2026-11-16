from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel


class ImageViewer(QLabel):
    def __init__(self):
        super().__init__("Import an image folder to begin")
        self.setObjectName("viewer")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(320, 240)
        self.image = QPixmap()

    def show_image(self, image):
        self.image = QPixmap.fromImage(image)
        self.refresh()

    def message(self, text):
        self.image = QPixmap()
        self.setText(text)

    def refresh(self):
        if not self.image.isNull():
            self.setPixmap(self.image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        self.refresh()
        super().resizeEvent(event)
