"""Startpunkt für das PyInstaller-Paket (Oberfläche)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()  # nötig für den Prozess-Pool im gepackten Programm
    from fotosortierer.cli import main
    sys.exit(main(sys.argv[1:]))
