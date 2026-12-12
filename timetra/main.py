import sys

from timetra.db.connection import connect, default_db_path
from timetra.db.repo import Repo
from timetra.services.sanpin import seed_once


def main() -> None:
    db_path = default_db_path()
    conn = connect(db_path)
    try:
        seed_once(Repo(conn))
        settings = db_path.with_name("settings.json")
        if "--tk" in sys.argv:
            import ctypes

            from timetra.ui.app import App as LegacyApp

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            LegacyApp(conn, settings).mainloop()
            return

        from PySide6.QtWidgets import QApplication

        from timetra.qt.app import App

        application = QApplication(sys.argv)
        application.setStyle("Fusion")
        window = App(conn, settings)
        window.show()
        application.exec()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
